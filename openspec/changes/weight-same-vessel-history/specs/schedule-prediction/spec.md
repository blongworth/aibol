# Spec Delta

## ADDED Requirements

### Requirement: Backtest on the replayed cruise's vessel
`aibol backtest <cruise>` SHALL treat the replayed cruise's vessel, taken from its cruise id, as the current vessel when it chooses and weights history. It SHALL NOT use the `vessel` setting for this.

#### Scenario: Replaying an Endeavor cruise from an Armstrong folder
- **WHEN** `aibol backtest en727` runs in a cruise folder whose settings say `vessel = "ar"`
- **THEN** the replay prefers Endeavor history
