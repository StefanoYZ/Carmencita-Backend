ALTER TABLE internal_users ADD COLUMN auth_version INTEGER NOT NULL DEFAULT 1;
ALTER TABLE internal_users ADD CONSTRAINT ck_internal_users_auth_version CHECK (auth_version >= 1);
ALTER TABLE internal_users ALTER COLUMN username DROP NOT NULL;
ALTER TABLE internal_users ALTER COLUMN password_hash DROP NOT NULL;
ALTER TABLE internal_users ADD CONSTRAINT ck_internal_users_credentials_pair
    CHECK ((username IS NULL) = (password_hash IS NULL));
ALTER TABLE roles ADD COLUMN can_authenticate BOOLEAN NOT NULL DEFAULT TRUE;
UPDATE roles SET can_authenticate = FALSE WHERE role_name = 'DRIVER';
