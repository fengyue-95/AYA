## ADDED Requirements

### Requirement: Manus-like Layout
The system SHALL render a three-column layout with a left navigation sidebar, a main content area, and an optional right panel that matches the provided Manus screenshots.

#### Scenario: Landing view
- **WHEN** the UI loads with no active task
- **THEN** the main area shows the hero prompt, large input, and action chips

#### Scenario: Active task view
- **WHEN** a task is in progress
- **THEN** the main area shows the task message, progress card, and right panel content

### Requirement: Visual Style
The system SHALL match the color palette, spacing, rounded card styles, and typography shown in the screenshots.

#### Scenario: Typography
- **WHEN** rendering headings and body text
- **THEN** sizes and weights appear similar to the reference layout

### Requirement: Responsive Behavior
The system SHALL remain usable on smaller screens by collapsing or stacking panels.

#### Scenario: Narrow layout
- **WHEN** viewport width is below desktop size
- **THEN** the right panel collapses below the main content or hides
