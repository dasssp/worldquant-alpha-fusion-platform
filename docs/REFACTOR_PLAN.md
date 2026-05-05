# Refactor Plan

## Scope boundary

- Do not edit existing files under:
  - `/Users/zghangyu/Desktop/zy/user`
  - `/Users/zghangyu/Desktop/zy/alpha-backtest`
- Build and validate the new stack under:
  - `/Users/zghangyu/Desktop/zy/alpha-fusion-platform`

## Phase 1 (done in this MVP)

1. New project scaffold
2. New sqlite schema for candidate and result lifecycle
3. Template bootstrap and expansion
4. Validation gate
5. Web-based generate/queue/run loop (dry simulation)

## Phase 2 (next coding pass)

1. Replace dry simulation with live BRAIN API integration
2. Add single/multi simulation executor policy
3. Persist API progress URL and retry lifecycle
4. Add fail taxonomy and auto repair queue creation

## Phase 3

1. Add scoring and pruning engine
2. Add stage transitions:
   - first -> second -> third order routing
3. Add check submission workflow and ranking board
4. Add report generation to `outputs/reports`

## Phase 4

1. Sync knowledge updates from run reports
2. Add governance:
   - duplicate-blocking
   - semantic whitelist hard gate
   - submitted expression no-resubmit checks
3. Add Python Alpha path with shared simulation pipeline

## Existing code migration map

1. `user/machine_lib.py`
- Extract API calls into `backend/brain_api.py`
- Extract factory logic into `backend/template_engine.py`
- Keep region-specific event logic as template data, not hardcoded loops

2. `user/app.py`
- Keep only UI concerns
- Use database-backed state, not large session memory state

3. `alpha-backtest/*.py`
- Keep as reference scripts
- Port stable logic module-by-module into new backend package

