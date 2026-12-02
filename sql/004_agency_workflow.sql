ALTER TABLE agencies ALTER COLUMN status SET DEFAULT 'INACTIVA';
CREATE INDEX ix_agencies_status ON agencies(status);
ALTER TABLE internal_users ADD CONSTRAINT uq_internal_users_agency UNIQUE(user_id, agency_id);
ALTER TABLE agency_admin_assignments ADD CONSTRAINT fk_agency_assignment_scope
    FOREIGN KEY(user_id, agency_id) REFERENCES internal_users(user_id, agency_id) ON DELETE RESTRICT;
ALTER TABLE roles ADD COLUMN permissions_configured BOOLEAN NOT NULL DEFAULT FALSE;
