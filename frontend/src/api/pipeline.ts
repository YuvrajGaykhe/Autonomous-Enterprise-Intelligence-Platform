/**
 * The pipeline view (spec §6.3; VS-02 plan A15). One read: the API computes the whole view on every
 * request and stores nothing. It needs a date; Auto has none until a run resolves one.
 */

import { getJson, type RequestOptions } from './client';
import { SOURCE_SYSTEM } from './risk';
import { pipelineViewResponse } from './schemas/pipeline';

export function fetchPipelineView(asOf: string, options: RequestOptions = {}) {
  const query = new URLSearchParams({ as_of: asOf, source_system: SOURCE_SYSTEM });
  return getJson(`/api/v1/pipeline/view?${query.toString()}`, pipelineViewResponse, options);
}
