/** Agent Builder data access, bound to the authenticated API client. */

import { api } from './api';
import type {
  Agent,
  AgentCatalog,
  AgentInput,
  AgentTestResult,
  AgentUpdateInput,
  AgentVersion,
  ValidationReport,
} from './agentTypes';

export type {
  Agent,
  AgentCatalog,
  AgentInput,
  AgentStatus,
  AgentTestResult,
  AgentUpdateInput,
  AgentVersion,
  CatalogEntry,
  ValidationIssue,
  ValidationReport,
} from './agentTypes';

export function listAgents(): Promise<Agent[]> {
  return api.listAgents();
}

export function getAgentCatalog(): Promise<AgentCatalog> {
  return api.getAgentCatalog();
}

export function createAgent(input: AgentInput): Promise<Agent> {
  return api.createAgent(input);
}

export function getAgent(agentId: string): Promise<Agent> {
  return api.getAgent(agentId);
}

export function updateAgent(
  agentId: string,
  changes: AgentUpdateInput,
): Promise<Agent> {
  return api.updateAgent(agentId, changes);
}

export function deleteAgent(agentId: string): Promise<void> {
  return api.deleteAgent(agentId);
}

export function validateAgent(agentId: string): Promise<ValidationReport> {
  return api.validateAgent(agentId);
}

export function publishAgent(agentId: string): Promise<Agent> {
  return api.publishAgent(agentId);
}

export function pauseAgent(agentId: string): Promise<Agent> {
  return api.pauseAgent(agentId);
}

export function duplicateAgent(agentId: string): Promise<Agent> {
  return api.duplicateAgent(agentId);
}

export function listAgentVersions(agentId: string): Promise<AgentVersion[]> {
  return api.listAgentVersions(agentId);
}

export function testAgent(
  agentId: string,
  message: string,
): Promise<AgentTestResult> {
  return api.testAgent(agentId, message);
}
