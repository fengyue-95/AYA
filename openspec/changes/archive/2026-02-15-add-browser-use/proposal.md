# Change: Add Browser-Use Service Integration

## Why
We need a first-class way to run browser automation tasks inside the project using `browser_use`, with structured JSON outputs suitable for downstream processing.

## What Changes
- Add a `service/` module that wraps `browser_use.Agent` with standard configuration.
- Add a schema utility for structured JSON output parsing/validation.
- Add tests demonstrating a structured extraction task.
- Add environment configuration for browser-use settings.
- Update dependencies to include `browser_use` and Playwright support.

## Impact
- Affected specs: `browser-use` (new capability)
- Affected code: `service/`, `util/`, `test/`, `.env`, `requirements.txt`
