## ADDED Requirements

### Requirement: Seed domain knowledge vectors
The system SHALL provide a repeatable way to embed and upsert domain knowledge documents into the vector database for retrieval testing.

#### Scenario: Seed domain knowledge into Qdrant
- **GIVEN** a domain knowledge JSONL dataset
- **WHEN** the seeding script is executed
- **THEN** vectors are upserted into the `domain_knowledge` collection with domain metadata
