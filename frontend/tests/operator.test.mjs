// Run with node --test tests/operator.test.mjs. Vite only transforms local modules in memory.
import test, { after } from 'node:test';
import assert from 'node:assert/strict';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

const server = await createServer({
  configFile: false, envFile: false, esbuild: { jsx: 'automatic' },
  server: { middlewareMode: true, hmr: false, watch: null },
  optimizeDeps: { noDiscovery: true, include: [] },
});
after(async () => server.close());
const { default: MessageView } = await server.ssrLoadModule('/src/features/whatsapp/MessageView.tsx');
const { default: LeadCard } = await server.ssrLoadModule('/src/features/dashboard/LeadCard.tsx');

function chat(overrides, props = {}) {
  return renderToStaticMarkup(React.createElement(MessageView, {
    conversation: { id: 'one', customer_phone: '12025550100', handler_type: 'ai',
      status: 'active', opted_out: false, ...overrides },
    messages: [], templates: [], allowTemplates: true, simulated: true,
    loading: false, sending: false, workspaceHold: false, automationPaused: false, ...props,
  }));
}
test('A scoped refusal or old STOP cannot override current server consent', () => {
  const html = chat({last_message_preview:'Stop calling me'}, {
    messages: [{id:'old',direction:'inbound',body:'STOP',created_at:'2026-01-01T00:00:00Z'}],
  });
  assert.doesNotMatch(html, /Opted Out|<textarea[^>]*disabled/);
  assert.match(html, /AI Active/);
});
test('STOP and UNKNOWN disable composer, template, PDF and resume', () => {
  for (const state of [{opted_out:true}, {unknown_delivery:true}]) {
    const html = chat({...state, handler_type:'human',status:'human_handling'});
    assert.match(html, /<textarea[^>]*disabled/);
    assert.doesNotMatch(html, /AI Active|Return to AI|type="file"|Send approved WhatsApp template/);
    assert.match(html, state.opted_out ? /Do not contact/ : /Check provider history/);
  }
});
test('Manual automation pause allows operator typing. Emergency stop blocks it.', () => {
  const paused = chat({}, {automationPaused:true});
  assert.match(paused, /AI paused/);
  assert.doesNotMatch(paused, /<textarea[^>]*disabled/);
  const stop = chat({}, {workspaceHold:true});
  assert.match(stop, /<textarea[^>]*disabled/);
  assert.doesNotMatch(stop, /AI Active/);
});
test('Lead card uses server advice and never fabricates a visit or forecast', () => {
  const html = renderToStaticMarkup(React.createElement(LeadCard, {lead:{
    id:'lead-1',customer_name:'Example',source:'whatsapp',temperature:'HOT',status:'NEW',
    summary:{confirmed:{},restrictions:['Opted out'],next_action:'Do not contact.'}
  }}));
  assert.match(html, /Opted out/);
  assert.match(html, /Do not contact/);
  assert.doesNotMatch(html, /Saturday|Probability|Execute Action/);
});
