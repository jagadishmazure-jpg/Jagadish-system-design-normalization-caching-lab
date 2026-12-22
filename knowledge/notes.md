# Knowledge notes - Normalization and Caching

- Normalization: one fact, one home. Other rows store the id, not a copy.
- Normal-form test: every fact depends on the key, the whole key, and
  nothing but the key.
- Denormalization is a measured trade: faster reads (no join, no scan)
  paid for with copy-maintenance and a repair/rebuild path.
- Normalize first. Denormalize only when a measured join or count is the
  bottleneck, and name the owner of keeping the copy true.
- Cache-aside: check cache; on miss read the database and save a copy with
  an expiry (TTL); on hit answer from memory.
- Write path: update the database, then DELETE the cache key. Deleting
  beats updating the cache because no slow reader can resurrect stale data.
- A cache holds copies for speed, never the only copy. A crash means
  slower reads, not lost data. Staleness until expiry/delete is the price.
- Stampede: a popular key expires and many requests reload at once. One
  reloads under a lock; the rest wait and share the fresh copy.
- Azure-first mapping: Azure Cache for Redis in front of Azure SQL /
  Cosmos DB; AWS ElastiCache, GCP Memorystore play the same role.
