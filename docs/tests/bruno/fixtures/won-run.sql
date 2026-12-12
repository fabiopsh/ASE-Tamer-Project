-- Terminal state reachable after two normal wins and a boss win in each of eight stages.
-- This fixture simulates progression; it does not fabricate battle history, rewards or XP.
-- Run only through run-won-fixture.py in its NEW isolated Compose project.
-- Both UUIDs come from real registration/starter APIs; this is the only SQL write in the suite.
BEGIN;
UPDATE runs
SET status = 'won', stage = 8, wins_in_stage = 3,
    bosses_defeated = ARRAY[1,2,3,4,5,6,7,8],
    ended_at = GREATEST(now(), started_at), version = version + 1
WHERE player_id = :'player_id'::uuid AND run_id = :'run_id'::uuid
    AND status = 'active' AND stage = 1 AND wins_in_stage = 0 AND bosses_defeated = '{}'
    AND NOT reset_pending AND NOT reset_done AND ended_at IS NULL
    AND active_battle_id IS NULL AND active_battle_template_id IS NULL
    AND active_battle_team_id IS NULL AND active_battle_started_at IS NULL
    AND active_battle_seed IS NULL AND active_battle_wild IS NULL AND active_battle_team IS NULL
    AND NOT EXISTS (SELECT 1 FROM battle_completions WHERE player_id = :'player_id'::uuid)
RETURNING run_id;
COMMIT;
