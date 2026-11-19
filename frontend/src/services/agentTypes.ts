/** Types mirroring the Agent Builder API (`backend/agent_builder/schemas.py`). */

export type AgentStatus = 'draft' | 'active' | 'paused';

export interface ValidationIssue {
  field: string;
  message: string;
}

export interface ValidationReport {
  valid: boolean;
  issues: ValidationIssue[];
}

export interface CatalogEntry {
  id: string;
  label: string;
  description: string;
  available: boolean;
  requires_connector?: string | null;
  kind: string;
}

export interface AgentCatalog {
  industry: string;
  generated_by: string;
  capabilities: CatalogEntry[];
  channels: CatalogEntry[];
  autonomy: CatalogEntry[];
}

export interface Agent {
  id: string;
  name: string;
  description: string;
  purpose: string;
  instructions: string;
  capabilities: string[];
  channel: string;
  autonomy: string;
  status: AgentStatus;
  version: number;
  validation: ValidationReport;
  created_by?: string | null;
  created_at: string;
  updated_at: string;
  published_at?: string | null;
}

export interface AgentVersion {
  id: string;
  version: number;
  snapshot: Record<string, unknown>;
  created_by?: string | null;
  created_at: string;
}

export interface AgentTestResult {
  source: string;
  intent: string;
  entities: Record<string, unknown>;
  matched_capability: string;
  capability_enabled: boolean;
  capability_available: boolean;
  tool_available: boolean;
  notes: string[];
  response_preview?: string | null;
}

export interface AgentInput {
  name: string;
  description: string;
  purpose: string;
  instructions: string;
  capabilities: string[];
  channel: string;
  autonomy: string;
}

export type AgentUpdateInput = Partial<AgentInput>;
