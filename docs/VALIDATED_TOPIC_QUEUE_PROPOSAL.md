# Validated topic queue proposal

The topic idea catalogue is a discovery backlog, not an article queue. Search
results remain inert until a live page is fetched from a curated vendor domain,
the vendor identity and multiple topic terms match, pricing signals are present,
and the lifecycle transition is recorded in the hash-chained audit log.

Community Q&A, forum, and discussion pages are not authoritative pricing
sources. The verification runner rechecks previously validated ideas and moves
a failed item to `held` rather than leaving a stale validation in place.

The queue-proposal workflow is manual-only. It converts only currently
validated and audited ideas into the existing article-job schema, then applies
the existing queue size, duplicate, overlap, and progress checks. It writes a
review artifact only. It never updates `config/article_jobs.json`, the topic
registry, progress state, or WordPress; it does not run article generation,
call Gemini, create drafts, or publish.
