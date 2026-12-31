# Insights: artifacts and freshness

Use `lib.insights.InsightFile` for managed insight artifacts.
It owns paths, filenames, model suffixes, selection and freshness
metadata. Skills must not recreate that logic or edit manifests.

## Naming, reading and saving

Pass the dataset, skill and canonical identifier to `InsightFile`.
Preserve existing identifiers and directory conventions. Use its
path properties and `content()` rather than reconstructing paths.

Use the supported `extension` argument for structured artifacts
such as JSON; not every insight is Markdown.

Save through `save()`. Manual precedence is applied during selection;
`save()` itself does not prevent overwriting a manual file.
Automated generation must preserve manual overrides.

`InsightFile.refreshed` is an in-memory flag, initially `False`, set to `True`
after a successful `save()` on that instance. This includes identical-content
saves, manual saves and saves without indexed revisions. It records a completed
save, not necessarily an LLM call or a content change. Freshly constructed or
selected objects start at `False`; return the saved object to preserve the flag.
It is not persisted, does not change reuse rules, and is not a delivery receipt.
A failed save does not set it or erase an earlier successful save on that instance.

When a workflow produces partial output, describe that limitation in its Markdown
for the deal lead. Such notices do not change InsightFile or its freshness rules.

## Selection and freshness

- `find(selection="reusable")`: manual override first, then a ranked
  model with matching configuration and indexed source revisions.
- `find(selection="manual")`: the manual version only. Use it instead of
  `"reusable"` when the caller asks for a forced refresh.
- `find(selection="any")`: preferred existing artifact without a
  freshness guarantee.
- `is_reusable()`: freshness of the exact file/model; does not select
  alternatives or apply manual-override precedence.
- `exists()`: file existence only.
- `find_all(selection="any")`: one preferred file per logical insight
  across startup/community datasets. Bulk reusable selection is unsupported.

Provide the relevant `source_datasets` and `config_key`, including
prompts, settings and supplied dependency content that affect the
result. Another insight changing does not automatically invalidate
this one.

Missing indexed source revisions prevent verified reuse. Saving may
still write the artifact without new freshness metadata.

Reusable selection logs cache hits and misses at INFO level. Rejected candidates
include the model, artifact path and all detected mismatch reasons. Dataset revision
changes name the datasets; configuration, prompt and input changes share one reason
without exposing their content. Missing files, freshness metadata and indexed
revisions are distinguished. Revision lookup stops at the first missing revision
and names that dataset. Logging does not change selection or freshness policy.

Use `has_insufficient_context()` to recognize the exact
`INSUFFICIENT_CONTEXT` sentinel; this is separate from freshness.

## Consumers and outputs

Insight-producing skill APIs return a flat `list[InsightFile]`,
including cached results.

Use `select_insights` for read-only selection of preferred stored
artifacts; it does not guarantee freshness.

Use `dataset_from_insight` to reconcile files in a generated dataset.
It can remove obsolete target files, supports `dry_run=True`, and
does not itself perform indexing.

Use shared `strip_model_tag` and `insight_model_slug` helpers when
interpreting existing filenames.
