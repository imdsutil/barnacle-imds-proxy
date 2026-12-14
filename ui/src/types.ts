// Copyright 2026 Matt Miller

// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at

// [http://www.apache.org/licenses/LICENSE-2.0](http://www.apache.org/licenses/LICENSE-2.0)

// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

/**
 * Connectivity status for a single configured IMDS IP address
 */
export interface AddressStatus {
  ip: string;
  connected: boolean;
}

/**
 * Container information from Docker Desktop
 */
export interface ContainerInfo {
  containerId: string;
  name: string;
  labels: Record<string, string>;
  addresses: AddressStatus[];
}

/**
 * Container entry as rendered, flagged when the backend sent a bad element
 */
export interface DisplayContainer extends ContainerInfo {
  malformed?: boolean;
}

/**
 * Settings response from backend
 */
export interface SettingsResponse {
  url?: string;
  customIPs?: string[];
}

/**
 * State of the IMDS proxy container
 */
export type ProxyContainerState = 'running' | 'paused' | 'stopped' | 'failed' | 'missing';

/**
 * Response from GET /containers
 */
export interface ContainersResponse {
  containers: ContainerInfo[];
  proxyStatus: ProxyContainerState;
}

/**
 * Type guard to validate settings response
 */
export const isSettingsResponse = (value: unknown): value is SettingsResponse => {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) {
    return false;
  }
  const v = value as Record<string, unknown>;
  if (v.url !== undefined && typeof v.url !== 'string') {
    return false;
  }
  return (
    v.customIPs === undefined ||
    (Array.isArray(v.customIPs) && v.customIPs.every((ip) => typeof ip === 'string'))
  );
};

/**
 * Type guard to validate a single container entry
 */
export const isContainerInfo = (value: unknown): value is ContainerInfo => {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) {
    return false;
  }
  const c = value as Record<string, unknown>;
  return (
    typeof c.containerId === 'string' &&
    typeof c.name === 'string' &&
    typeof c.labels === 'object' &&
    c.labels !== null &&
    Array.isArray(c.addresses)
  );
};

/**
 * Type guard to validate containers response
 */
export const isContainersResponse = (value: unknown): value is ContainersResponse => {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) {
    return false;
  }
  const v = value as Record<string, unknown>;
  return Array.isArray(v.containers) && typeof v.proxyStatus === 'string';
};

/**
 * One IMDS request the proxy handled for a container. Secrets are redacted by
 * the proxy before it stores the record.
 */
export interface RequestRecord {
  time: string;
  method: string;
  path: string;
  status: number;
  durationMs: number;
  error?: string;
  requestHeaders?: Record<string, string[]>;
  responseHeaders?: Record<string, string[]>;
  responseBody?: string;
}
