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

import React, { useEffect, useState } from 'react';
import { Box, Stack, Typography } from '@mui/material';
import { RequestRecord } from '../types';
import { CONTAINER_POLL_INTERVAL_MS } from '../constants';

interface RequestLogProps {
  containerId: string;
  load: (containerId: string) => Promise<RequestRecord[]>;
}

const mono = { fontFamily: 'monospace', wordBreak: 'break-all' } as const;

const formatHeaders = (headers?: Record<string, string[]>) =>
  Object.entries(headers ?? {})
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([name, values]) => `${name}: ${values.join(', ')}`)
    .join('\n');

/** Recent IMDS requests for one container, refreshed while it is shown. */
export function RequestLog({ containerId, load }: RequestLogProps) {
  const [records, setRecords] = useState<RequestRecord[] | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let active = true;
    const refresh = () =>
      load(containerId)
        .then((r) => { if (active) { setRecords(r ?? []); setFailed(false); } })
        .catch(() => { if (active) setFailed(true); });
    refresh();
    const interval = setInterval(refresh, CONTAINER_POLL_INTERVAL_MS);
    return () => { active = false; clearInterval(interval); };
  }, [containerId, load]);

  return (
    <Box sx={{ mt: 2 }}>
      <Typography variant="subtitle2" gutterBottom>
        Recent IMDS requests
      </Typography>
      {failed && records === null && (
        <Typography variant="body2" color="text.secondary">Could not load requests</Typography>
      )}
      {records !== null && records.length === 0 && (
        <Typography variant="body2" color="text.secondary">No IMDS requests yet</Typography>
      )}
      {records?.map((r) => (
        <Box component="details" key={`${r.time}-${r.method}-${r.path}`} sx={{ mb: 0.5 }}>
          <Box component="summary" sx={{ cursor: 'pointer' }}>
            <Stack direction="row" spacing={2} component="span" sx={{ display: 'inline-flex' }}>
              <Typography variant="body2" component="span" color="text.secondary" sx={mono}>
                {new Date(r.time).toLocaleTimeString()}
              </Typography>
              <Typography variant="body2" component="span" sx={mono}>{r.method}</Typography>
              <Typography variant="body2" component="span" sx={mono}>{r.path}</Typography>
              <Typography variant="body2" component="span" color={r.status >= 400 ? 'error' : 'success.main'} sx={mono}>
                {r.status}
              </Typography>
              <Typography variant="body2" component="span" color="text.secondary" sx={mono}>{r.durationMs}ms</Typography>
              {r.error && <Typography variant="body2" component="span" color="error">{r.error}</Typography>}
            </Stack>
          </Box>
          <Box component="pre" sx={{ ...mono, whiteSpace: 'pre-wrap', fontSize: '0.75rem', m: 0, ml: 2, mt: 0.5 }}>
            {[
              'Sent to server:', formatHeaders(r.requestHeaders),
              '', 'Response headers:', formatHeaders(r.responseHeaders),
              '', 'Response body:', r.responseBody ?? '',
            ].join('\n')}
          </Box>
        </Box>
      ))}
    </Box>
  );
}
