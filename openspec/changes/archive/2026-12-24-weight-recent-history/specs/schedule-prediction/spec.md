# Spec Delta

## ADDED Requirements

### Requirement: Backtest ages history from the replay time
`aibol backtest <cruise>` SHALL measure each past cruise's age from the replay time, not from the current date, when it weights transit and tow speed history. Cruises other than the replayed one SHALL be used as history whether they started before or after it. A cruise starting after the replay time SHALL get age 0.

#### Scenario: Replaying a 2024 cruise
- **WHEN** `aibol backtest en712` replays February 2024 with a 1-year half-life
- **THEN** a cruise from February 2023 is weighted about 0.5, the same as a live prediction would have weighted it then

#### Scenario: Later cruise in a replay
- **WHEN** the replay time is before a past cruise's start
- **THEN** that cruise's samples are weighted 1

## REMOVED Requirements

### Requirement: Backtest on the replayed cruise's vessel
**Reason**: Vessel no longer selects or weights history.
**Migration**: None. Backtests weight history by age from the replay time ("Backtest ages history from the replay time").
