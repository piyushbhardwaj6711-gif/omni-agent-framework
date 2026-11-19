/** Connector catalogue data access, bound to the authenticated API client. */

import { api } from './api';
import type {
  Connector,
  ConnectorCatalog,
  WhatsAppConnectPayload,
  WhatsAppStatus,
  WhatsAppTestMessagePayload,
  WhatsAppTestMessageResult,
} from './connectorTypes';

export type { Connector, ConnectorCatalog, ConnectorStatus } from './connectorTypes';
export type {
  WhatsAppConnectPayload,
  WhatsAppStatus,
  WhatsAppTestMessagePayload,
  WhatsAppTestMessageResult,
} from './connectorTypes';

export function listConnectors(): Promise<ConnectorCatalog> {
  return api.getConnectors();
}

export function getConnector(connectorId: string): Promise<Connector> {
  return api.getConnector(connectorId);
}

// ---------------------------------------------------------------------------
// WhatsApp Business Connector
// ---------------------------------------------------------------------------

export function getWhatsAppStatus(): Promise<WhatsAppStatus> {
  return api.getWhatsAppStatus();
}

export function connectWhatsApp(payload: WhatsAppConnectPayload): Promise<WhatsAppStatus> {
  return api.connectWhatsApp(payload);
}

export function disconnectWhatsApp(): Promise<{ success: boolean }> {
  return api.disconnectWhatsApp();
}

export function sendWhatsAppTestMessage(
  payload: WhatsAppTestMessagePayload,
): Promise<WhatsAppTestMessageResult> {
  return api.sendWhatsAppTestMessage(payload);
}
