## MODIFIED Requirements
### Requirement: DAO CRUD and batch queries
The system SHALL provide DAO operations for CRUD and batch queries on both tables, and these MySQL DAO implementations SHALL live under the storage namespace rather than a top-level package.

#### Scenario: Batch query domains
- **WHEN** a batch query is performed by a list of `domain_id` values
- **THEN** all matching domain records are returned

#### Scenario: Batch query templates
- **WHEN** a batch query is performed by a list of `domain_id` values
- **THEN** all matching templates are returned

#### Scenario: DAO implementation is organized under storage
- **WHEN** developers maintain prompt/domain persistence code
- **THEN** the MySQL ORM/DAO implementation files are located under `service/storage`-scoped directories
- **AND** repository top-level packages do not expose the primary DAO implementation path
