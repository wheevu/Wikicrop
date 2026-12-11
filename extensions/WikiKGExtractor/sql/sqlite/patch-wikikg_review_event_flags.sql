-- Additive review flags for second-review requests; null when unset.
ALTER TABLE /*_*/wikikg_review_event
  ADD COLUMN wikikg_flags BLOB DEFAULT NULL;
