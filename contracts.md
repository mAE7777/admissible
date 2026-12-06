# Trust boundaries

- The local browser and service handle sensitive input and restored output. Do not add request-body
  logging, analytics, remote fonts, or CDN assets. Keep the application usable without third-party assets.
- Keep synthetic benchmark and scenario egress separate from the product path. Do not run live
  evaluations with private records or mistake a historical replay for current-model evidence.
- A clearance is scoped to the tested text and checks. When an identifying fact is essential to
  the task, prefer a hold to changing the meaning or implying broader privacy.
