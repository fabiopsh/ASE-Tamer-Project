package it.unipi.ase.tamer.encounters.api;

import static io.restassured.RestAssured.given;
import static org.hamcrest.Matchers.equalTo;
import static org.hamcrest.Matchers.hasSize;
import static org.hamcrest.Matchers.notNullValue;
import static org.hamcrest.Matchers.nullValue;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import io.quarkus.test.junit.QuarkusTest;
import io.quarkus.test.security.TestSecurity;
import io.quarkus.test.security.jwt.Claim;
import io.quarkus.test.security.jwt.JwtSecurity;
import it.unipi.ase.tamer.encounters.client.PlayerProfile;
import it.unipi.ase.tamer.encounters.error.ApiException;
import jakarta.ws.rs.ProcessingException;
import java.util.List;
import java.util.UUID;
import org.junit.jupiter.api.Test;

/** EN-1: lazy run opening (pull from players), encounters and runs read endpoints. */
@QuarkusTest
class RunsApiTest extends ApiTestBase {

    static final String OTHER = "0b9d4c1e-62f7-4d0a-8f61-5d6e9a1c2b33";
    static final UUID OTHER_ID = UUID.fromString(OTHER);

    @Test
    void openRunServiceIsIdempotentAndRejectsConflicts() {
        UUID id = UUID.randomUUID();
        var first = runService.open(id, OTHER_ID);
        assertTrue(first.created());
        assertEquals(id, first.run().runId());
        assertEquals("active", first.run().status());
        assertEquals(1, first.run().stage());

        var repeat = runService.open(id, OTHER_ID);
        assertFalse(repeat.created());
        assertEquals(id, repeat.run().runId());

        // a second active run for the same player
        ApiException secondActive = assertThrows(ApiException.class,
                () -> runService.open(UUID.randomUUID(), OTHER_ID));
        assertEquals(409, secondActive.status());
        assertEquals("RUN_CONFLICT", secondActive.code());

        // the same run id for another player
        ApiException foreignOwner = assertThrows(ApiException.class,
                () -> runService.open(id, PLAYER_ID));
        assertEquals(409, foreignOwner.status());
    }

    @Test
    @TestSecurity(user = "other", roles = "player")
    @JwtSecurity(claims = @Claim(key = "sub", value = OTHER))
    void lazyOpenPullsPreRunStateOnceAndDoesNotReopenCompletedRun() {
        UUID lazyRunId = UUID.randomUUID();

        // Starters not yet chosen -> no run opened
        when(players.get(OTHER_ID)).thenReturn(new PlayerProfile(OTHER_ID, lazyRunId, false));
        given().get("/api/runs/current").then().statusCode(404).body("error", equalTo("NO_ACTIVE_RUN"));

        // Starters chosen -> first request opens the run lazily
        when(players.get(OTHER_ID)).thenReturn(new PlayerProfile(OTHER_ID, lazyRunId, true));
        given().get("/api/runs/current").then().statusCode(200)
                .body("run_id", equalTo(lazyRunId.toString()))
                .body("status", equalTo("active"))
                .body("stage", equalTo(1))
                .body("wins_in_stage", equalTo(0))
                .body("bosses_defeated", hasSize(0))
                .body("boss_available", equalTo(false))
                .body("ended_at", nullValue());

        // Subsequent requests hit local DB fast path (no further calls to players)
        given().get("/api/encounters").then().statusCode(200).body("template_id", equalTo(List.of(11, 12, 13)));
        given().get("/api/runs/current").then().statusCode(200).body("run_id", equalTo(lazyRunId.toString()));
        verify(players, times(2)).get(OTHER_ID);

        // Transition run to a terminal state (abandoned) and confirm it is never reopened even if players still
        // reports the ended run_id with starters_chosen=true
        given().post("/api/runs/current/abandon").then().statusCode(200)
                .body("run_id", equalTo(lazyRunId.toString()))
                .body("status", equalTo("abandoned"))
                .body("reset_pending", equalTo(false))
                .body("ended_at", notNullValue());
        given().get("/api/runs/current").then().statusCode(404).body("error", equalTo("NO_ACTIVE_RUN"));
        given().get("/api/encounters").then().statusCode(409).body("error", equalTo("NO_ACTIVE_RUN"));
        given().get("/api/runs").then().statusCode(200)
                .body("items", hasSize(1))
                .body("items[0].run_id", equalTo(lazyRunId.toString()))
                .body("items[0].status", equalTo("abandoned"));
        assertEquals("abandoned", runService.find(lazyRunId).status);
    }

    @Test
    @TestSecurity(user = "other", roles = "player")
    @JwtSecurity(claims = @Claim(key = "sub", value = OTHER))
    void lazyOpenPropagates503WhenPlayersUnavailable() {
        when(players.get(OTHER_ID)).thenThrow(new ProcessingException("players down"));
        given().get("/api/runs/current").then().statusCode(503).body("error", equalTo("DEPENDENCY_UNAVAILABLE"));
    }

    @Test
    @TestSecurity(user = "ash", roles = "player")
    @JwtSecurity(claims = @Claim(key = "sub", value = PLAYER))
    void removedInternalRunsEndpointIsNotExposed() {
        given().post("/internal/runs").then().statusCode(404);
    }

    @Test
    void publicEndpointsNeedAToken() {
        given().get("/api/encounters").then().statusCode(401).body("error", equalTo("UNAUTHORIZED"));
        given().get("/api/runs/current").then().statusCode(401);
        given().get("/api/battles/current").then().statusCode(401);
    }

    @Test
    @TestSecurity(user = "ash", roles = "player")
    @JwtSecurity(claims = @Claim(key = "sub", value = PLAYER))
    void encountersOfStageOne() {
        given().get("/api/encounters").then().statusCode(200)
                .body("template_id", equalTo(List.of(11, 12, 13)))
                .body("[0].name", equalTo("Drowsy Meadow"))
                .body("[0].stage", equalTo(1))
                .body("[0].element", equalTo("dream"))
                .body("[0].is_boss", equalTo(false))
                .body("[0].boss_monster_id", nullValue())
                .body("[0].level_min", equalTo(1))
                .body("[0].level_max", equalTo(3))
                .body("[0].rarity_weights.common", equalTo(100))
                .body("[0].rarity_weights.rare", equalTo(0));
        given().get("/api/encounters/12").then().statusCode(200).body("element", equalTo("echo"));
        given().get("/api/encounters/14").then().statusCode(404).body("error", equalTo("NOT_FOUND"));
        given().get("/api/encounters/21").then().statusCode(404);

        updateRun(r -> r.winsInStage = 2);
        given().get("/api/runs/current").then().statusCode(200).body("boss_available", equalTo(true));
        given().get("/api/encounters/14").then().statusCode(200)
                .body("is_boss", equalTo(true))
                .body("boss_monster_id", equalTo(31))
                .body("level_min", equalTo(5));
    }

    @Test
    @TestSecurity(user = "ash", roles = "player")
    @JwtSecurity(claims = @Claim(key = "sub", value = PLAYER))
    void runsAreScopedAndPaginated() {
        given().get("/api/runs/current").then().statusCode(200)
                .body("run_id", equalTo(runId.toString()))
                .body("status", equalTo("active"))
                .body("stage", equalTo(1))
                .body("started_at", notNullValue())
                .body("battle_in_progress", equalTo(false))
                .body("reset_pending", equalTo(false));
        given().get("/api/runs/" + runId).then().statusCode(200).body("run_id", equalTo(runId.toString()));
        given().get("/api/runs").then().statusCode(200)
                .body("items", hasSize(1))
                .body("page", equalTo(0))
                .body("size", equalTo(20))
                .body("total_items", equalTo(1))
                .body("total_pages", equalTo(1));
        given().queryParam("size", 51).get("/api/runs").then().statusCode(400).body("error", equalTo("VALIDATION_ERROR"));
        given().queryParam("page", -1).get("/api/runs").then().statusCode(400);

        UUID foreign = UUID.randomUUID();
        runService.open(foreign, UUID.fromString(OTHER));
        given().get("/api/runs/" + foreign).then().statusCode(404).body("error", equalTo("NOT_FOUND"));
        given().get("/api/runs/" + UUID.randomUUID()).then().statusCode(404);
        given().get("/api/runs").then().statusCode(200).body("items", hasSize(1));
    }

    @Test
    @TestSecurity(user = "ash", roles = "player")
    @JwtSecurity(claims = @Claim(key = "sub", value = PLAYER))
    void withoutActiveRun() {
        updateRun(r -> {
            r.status = "lost";
            r.resetDone = true;
        });
        given().get("/api/runs/current").then().statusCode(404).body("error", equalTo("NO_ACTIVE_RUN"));
        given().get("/api/encounters").then().statusCode(409).body("error", equalTo("NO_ACTIVE_RUN"));
        given().get("/api/runs").then().statusCode(200).body("items[0].status", equalTo("lost"));
    }
}
