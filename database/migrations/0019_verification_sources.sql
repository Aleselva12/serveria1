-- Keep existing history and accept the two scheduler origins.
ALTER TABLE project_health_results DROP CONSTRAINT project_health_results_source_check,
 ADD CONSTRAINT project_health_results_source_check
 CHECK (source IN ('periodic','manual','ci','updater','nightly','auto'));
