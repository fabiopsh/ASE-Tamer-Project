package it.unipi.ase.tamer.encounters.service;

import io.quarkus.narayana.jta.QuarkusTransaction;
import it.unipi.ase.tamer.encounters.client.MonstersClient;
import it.unipi.ase.tamer.encounters.client.NewRunRequest;
import it.unipi.ase.tamer.encounters.client.PlayersClient;
import it.unipi.ase.tamer.encounters.client.RunIdRequest;
import it.unipi.ase.tamer.encounters.client.TeamsClient;
import it.unipi.ase.tamer.encounters.domain.Run;
import it.unipi.ase.tamer.encounters.error.ApiException;
import jakarta.enterprise.context.ApplicationScoped;
import jakarta.inject.Inject;
import jakarta.persistence.LockModeType;
import java.util.UUID;
import org.eclipse.microprofile.rest.client.inject.RestClient;
import org.jboss.logging.Logger;

/**
 * {@code RunResetService} (docs/plan/07-encounters.md, "Run reset"), after a defeat, an abandon, or
 * {@code POST /api/runs} on a won run.
 *
 * <p><b>Run-transition ownership:</b> {@code encounters} owns the active run lifecycle and orchestrates
 * end-of-run cleanup; {@code players} owns the pre-run state ({@code current_run_id}, starter pool,
 * {@code starters_chosen}) and opens the next run in {@code encounters} when the player picks starters.
 *
 * <ol>
 *   <li>{@link #begin}: status ({@code lost | abandoned}, or {@code won} kept), {@code ended_at},
 *       {@code reset_pending = true} in one transaction (for a defeat this is part of the battle completion);</li>
 *   <li>{@link #resume}: flush collection-mutating outbox steps ({@code rewardDone && xpDone}) before archiving,
 *       then call {@code monsters.archive}, {@code teams.reset}, {@code players.newRun}, and finally set
 *       {@code reset_pending = false}, {@code reset_done = true}.</li>
 * </ol>
 *
 * <p><b>Decoupling from {@code history}:</b> {@code resume()} still attempts pending history writes
 * opportunistically, but does <em>not</em> postpone archiving or the next starter pool when {@code history}
 * is temporarily unavailable. The full history payload (including {@code reward.owned_id} once reward is done)
 * is already durably stored in {@code battle_completions.payload} and delivered asynchronously by lazy
 * recovery and {@link EncounterSweepScheduler}.
 *
 * <p>Every step is idempotent, so {@link #resume} can always be re-run safely from the start after any
 * mid-saga failure. Permanent 4xx responses ({@link it.unipi.ase.tamer.encounters.client.RemoteClientError})
 * are logged and skipped so {@code reset_pending} does not wedge forever, while transient 5xx / network
 * errors remain retryable.
 */
@ApplicationScoped
public class RunResetService {

    private static final Logger LOG = Logger.getLogger(RunResetService.class);

    @Inject
    BattleCompletionService completions;

    @Inject
    TimeSource time;

    @Inject
    @RestClient
    MonstersClient monsters;

    @Inject
    @RestClient
    TeamsClient teams;

    @Inject
    @RestClient
    PlayersClient players;

    /** Step 1: {@code status} is {@code lost}, {@code abandoned} or {@code won} (kept). No-op once reset. */
    public void begin(UUID runId, String status) {
        QuarkusTransaction.requiringNew().run(() -> {
            Run run = Run.findById(runId, LockModeType.PESSIMISTIC_WRITE);
            if (run == null || run.resetDone || run.resetPending) {
                return;
            }
            run.status = status;
            if (run.endedAt == null) {
                run.endedAt = time.now();
            }
            run.resetPending = true;
        });
    }

    /**
     * Steps 2–6. Failure → {@code 503 DEPENDENCY_UNAVAILABLE}; {@code reset_pending} stays true and the lazy
     * recovery resumes the reset at the next request of the player.
     */
    public void resume(UUID runId) {
        Run run = QuarkusTransaction.requiringNew().call(() -> Run.<Run>findById(runId));
        if (run == null || !run.resetPending) {
            return;
        }
        for (UUID encounterId : completions.pendingForRun(runId)) {
            if (!completions.process(encounterId).collectionDone()) {
                throw ApiException.dependencyUnavailable(
                        new IllegalStateException("Collection side effects for battle " + encounterId + " still pending"));
            }
        }
        UUID playerId = run.playerId;
        runRemoteStep("monsters.archive", runId, () -> monsters.archive(playerId, new RunIdRequest(runId)));
        runRemoteStep("teams.reset", runId, () -> teams.reset(playerId, new RunIdRequest(runId)));
        runRemoteStep("players.newRun", runId, () -> players.newRun(playerId, new NewRunRequest(runId)));
        QuarkusTransaction.requiringNew().run(() -> {
            Run row = Run.findById(runId, LockModeType.PESSIMISTIC_WRITE);
            row.resetPending = false;
            row.resetDone = true;
        });
    }

    private void runRemoteStep(String step, UUID runId, Runnable call) {
        try {
            call.run();
        } catch (ApiException e) {
            throw e;
        } catch (RuntimeException e) {
            if (Remote.permanent(e)) {
                LOG.warnf("Run reset %s: %s rejected permanently (%s); step skipped", runId, step, e.getMessage());
                return;
            }
            throw ApiException.dependencyUnavailable(e);
        }
    }
}
