package it.unipi.ase.tamer.monsters.api;

import static io.restassured.RestAssured.given;
import static org.hamcrest.Matchers.containsString;
import static org.hamcrest.Matchers.equalTo;
import static org.hamcrest.Matchers.everyItem;
import static org.hamcrest.Matchers.greaterThan;
import static org.hamcrest.Matchers.hasItems;
import static org.hamcrest.Matchers.hasSize;
import static org.hamcrest.Matchers.nullValue;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import io.quarkus.narayana.jta.QuarkusTransaction;
import io.quarkus.test.junit.QuarkusTest;
import io.quarkus.test.security.TestSecurity;
import io.quarkus.test.security.jwt.Claim;
import io.quarkus.test.security.jwt.JwtSecurity;
import io.restassured.http.ContentType;
import it.unipi.ase.tamer.monsters.api.dto.ArchiveRequest;
import it.unipi.ase.tamer.monsters.api.dto.StarterGrantRequest;
import it.unipi.ase.tamer.monsters.domain.OwnedMonster;
import it.unipi.ase.tamer.monsters.domain.XpGrant;
import it.unipi.ase.tamer.monsters.service.CollectionService;
import jakarta.inject.Inject;
import java.util.List;
import java.util.UUID;
import java.util.stream.Collectors;
import java.util.stream.IntStream;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

@QuarkusTest
class MonstersResourceTest {

    private static final String PLAYER_ID = "22222222-2222-4222-8222-222222222222";
    private static final UUID OTHER_PLAYER_ID = UUID.fromString("33333333-3333-4333-8333-333333333333");

    @Inject
    CollectionService collectionService;

    @BeforeEach
    void cleanOwnedData() {
        QuarkusTransaction.requiringNew().run(() -> {
            XpGrant.deleteAll();
            OwnedMonster.deleteAll();
        });
    }

    @Test
    @TestSecurity(user = "ash", roles = "player")
    @JwtSecurity(claims = @Claim(key = "sub", value = PLAYER_ID))
    void catalogueSeedPaginationFiltersAndDetails() {
        // V2 seed: 100 monsters, 28 abilities, 7 elements
        given().queryParam("page", 0).queryParam("size", 10)
                .get("/api/monsters")
                .then().statusCode(200)
                .body("total_items", equalTo(100))
                .body("total_pages", equalTo(10))
                .body("items", hasSize(10));

        given().get("/api/abilities")
                .then().statusCode(200)
                .body("$", hasSize(28));

        given().get("/api/abilities/1")
                .then().statusCode(200)
                .body("ability_id", equalTo(1));

        given().get("/api/abilities/9999")
                .then().statusCode(404)
                .body("error", equalTo("NOT_FOUND"));

        given().get("/api/elements")
                .then().statusCode(200)
                .body("cycle", hasSize(7));

        // Element & rarity filters
        given().queryParam("element", "dream").queryParam("rarity", "common").queryParam("size", 50)
                .get("/api/monsters")
                .then().statusCode(200)
                .body("total_items", greaterThan(0))
                .body("items.element", everyItem(equalTo("dream")))
                .body("items.rarity", everyItem(equalTo("common")));

        // Invalid filters -> 400
        given().queryParam("element", "fire")
                .get("/api/monsters")
                .then().statusCode(400)
                .body("error", equalTo("VALIDATION_ERROR"));

        given().queryParam("rarity", "mythic")
                .get("/api/monsters")
                .then().statusCode(400)
                .body("error", equalTo("VALIDATION_ERROR"));

        // ids filter
        given().queryParam("ids", "1,2,3")
                .get("/api/monsters")
                .then().statusCode(200)
                .body("total_items", equalTo(3))
                .body("items.monster_id", hasItems(1, 2, 3));

        // Detail valid & 404
        given().get("/api/monsters/1")
                .then().statusCode(200)
                .body("monster_id", equalTo(1))
                .body("name", equalTo("Snoozle"))
                .body("base_stats.hp", equalTo(38))
                .body("ability.ability_id", equalTo(3));

        given().get("/api/monsters/9999")
                .then().statusCode(404)
                .body("error", equalTo("NOT_FOUND"));
    }

    @Test
    void unauthenticatedCatalogueReturns401WithBearerChallenge() {
        given().get("/api/monsters")
                .then().statusCode(401)
                .header("WWW-Authenticate", containsString("Bearer"))
                .body("error", equalTo("UNAUTHORIZED"));
    }

    @Test
    void spritesArePublicCacheableAndValidateFilename() {
        byte[] bytes = given().get("/images/monsters/001.png")
                .then().statusCode(200)
                .header("Content-Type", containsString("image/png"))
                .header("Cache-Control", containsString("max-age=86400"))
                .extract().asByteArray();
        assertTrue(bytes.length > 0);

        given().head("/images/monsters/001.png")
                .then().statusCode(200)
                .header("Content-Type", containsString("image/png"))
                .header("Cache-Control", containsString("max-age=86400"));

        given().get("/images/monsters/999.png")
                .then().statusCode(404);

        given().get("/images/monsters/invalid.png")
                .then().statusCode(404);
    }

    @Test
    @TestSecurity(user = "encounters", roles = "service")
    void internalCollectionOperationsAreIdempotentAndValidateErrors() {
        UUID pid = UUID.fromString(PLAYER_ID);
        UUID runId = UUID.randomUUID();
        UUID encounterId = UUID.randomUUID();
        UUID xpEncounterId = UUID.randomUUID();

        // Grant starters (201 then 200 idempotent)
        String starterBody = "{\"run_id\": \"" + runId + "\", \"monster_ids\": [1, 2, 3]}";
        List<String> starterIds = given().contentType(ContentType.JSON).body(starterBody)
                .post("/internal/collections/" + pid + "/starters")
                .then().statusCode(201)
                .body("$", hasSize(3))
                .extract().jsonPath().getList("owned_id", String.class);

        List<String> repeatedStarterIds = given().contentType(ContentType.JSON).body(starterBody)
                .post("/internal/collections/" + pid + "/starters")
                .then().statusCode(200)
                .extract().jsonPath().getList("owned_id", String.class);
        assertEquals(starterIds, repeatedStarterIds);

        // Unknown monster id in starters -> 400 (not 404)
        given().contentType(ContentType.JSON)
                .body("{\"run_id\": \"" + UUID.randomUUID() + "\", \"monster_ids\": [1, 2, 9999]}")
                .post("/internal/collections/" + pid + "/starters")
                .then().statusCode(400);

        // Grant reward (201 then 200 idempotent on encounter_id)
        String rewardBody = "{\"run_id\": \"" + runId + "\", \"monster_id\": 4, \"level\": 3, "
                + "\"encounter_id\": \"" + encounterId + "\", \"source\": \"encounter\"}";
        String rewardOwnedId = given().contentType(ContentType.JSON).body(rewardBody)
                .post("/internal/collections/" + pid + "/monsters")
                .then().statusCode(201)
                .body("monster_id", equalTo(4))
                .body("level", equalTo(3))
                .extract().path("owned_id");

        String repeatedRewardId = given().contentType(ContentType.JSON).body(rewardBody)
                .post("/internal/collections/" + pid + "/monsters")
                .then().statusCode(200)
                .extract().path("owned_id");
        assertEquals(rewardOwnedId, repeatedRewardId);

        // Grant XP to two monsters (idempotent on encounter_id: verify stored XP and level for every monster)
        String targetOwned1 = starterIds.get(0);
        String targetOwned2 = starterIds.get(1);
        String xpBody = "{\"encounter_id\": \"" + xpEncounterId + "\", \"owned_ids\": [\"" + targetOwned1
                + "\", \"" + targetOwned2 + "\"], \"xp\": 15}";
        var firstXp = given().contentType(ContentType.JSON).body(xpBody)
                .post("/internal/collections/" + pid + "/xp")
                .then().statusCode(200)
                .body("$", hasSize(2))
                .extract().jsonPath();
        int level1 = firstXp.getInt("[0].level_after");
        int xp1 = firstXp.getInt("[0].xp");
        int level2 = firstXp.getInt("[1].level_after");
        int xp2 = firstXp.getInt("[1].xp");
        assertTrue(xp1 > 0 || level1 > 1);
        assertEquals(level1, level2);
        assertEquals(xp1, xp2);

        // Retry the exact same XP grant: neither level nor stored XP may change on any affected monster
        given().contentType(ContentType.JSON).body(xpBody)
                .post("/internal/collections/" + pid + "/xp")
                .then().statusCode(200)
                .body("$", hasSize(2))
                .body("[0].owned_id", equalTo(targetOwned1))
                .body("[0].level_before", equalTo(level1))
                .body("[0].level_after", equalTo(level1))
                .body("[0].xp", equalTo(xp1))
                .body("[1].owned_id", equalTo(targetOwned2))
                .body("[1].level_before", equalTo(level2))
                .body("[1].level_after", equalTo(level2))
                .body("[1].xp", equalTo(xp2));

        // Verify persisted XP and level in storage for every affected monster
        var storedInstances = given().queryParam("ids", targetOwned1 + "," + targetOwned2)
                .get("/internal/collections/" + pid + "/instances")
                .then().statusCode(200)
                .body("$", hasSize(2))
                .extract().jsonPath();
        java.util.Map<String, Integer> storedXp = new java.util.HashMap<>();
        java.util.Map<String, Integer> storedLevel = new java.util.HashMap<>();
        for (int i = 0; i < 2; i++) {
            storedXp.put(storedInstances.getString("[" + i + "].owned_id"), storedInstances.getInt("[" + i + "].xp"));
            storedLevel.put(storedInstances.getString("[" + i + "].owned_id"), storedInstances.getInt("[" + i + "].level"));
        }
        assertEquals(xp1, storedXp.get(targetOwned1));
        assertEquals(level1, storedLevel.get(targetOwned1));
        assertEquals(xp2, storedXp.get(targetOwned2));
        assertEquals(level2, storedLevel.get(targetOwned2));

        // Instances batch lookup & validation error codes
        String targetOwned = targetOwned1;
        given().queryParam("ids", targetOwned + "," + rewardOwnedId)
                .get("/internal/collections/" + pid + "/instances")
                .then().statusCode(200)
                .body("$", hasSize(2));

        given().queryParam("ids", "not-a-uuid")
                .get("/internal/collections/" + pid + "/instances")
                .then().statusCode(400)
                .body("error", equalTo("VALIDATION_ERROR"));

        String fiftyOneIds = IntStream.range(0, 51)
                .mapToObj(i -> UUID.randomUUID().toString())
                .collect(Collectors.joining(","));
        given().queryParam("ids", fiftyOneIds)
                .get("/internal/collections/" + pid + "/instances")
                .then().statusCode(400)
                .body("error", equalTo("VALIDATION_ERROR"));

        // Archive (4 active -> 4, repeat -> 0)
        String archiveBody = "{\"run_id\": \"" + runId + "\"}";
        given().contentType(ContentType.JSON).body(archiveBody)
                .post("/internal/collections/" + pid + "/archive")
                .then().statusCode(200)
                .body("count", equalTo(4));

        given().contentType(ContentType.JSON).body(archiveBody)
                .post("/internal/collections/" + pid + "/archive")
                .then().statusCode(200)
                .body("count", equalTo(0));
    }

    @Test
    @TestSecurity(user = "ash", roles = "player")
    @JwtSecurity(claims = @Claim(key = "sub", value = PLAYER_ID))
    void playerCollectionViewsAndNicknamePatch() {
        UUID pid = UUID.fromString(PLAYER_ID);
        UUID runId = UUID.randomUUID();
        var ownGrant = collectionService.starters(pid, new StarterGrantRequest(runId, List.of(1, 2, 3)));
        var otherGrant = collectionService.starters(OTHER_PLAYER_ID,
                new StarterGrantRequest(UUID.randomUUID(), List.of(1, 2, 3)));
        UUID ownId = ownGrant.starters().getFirst().ownedId();
        UUID foreignId = otherGrant.starters().getFirst().ownedId();

        // Active collection & own vs foreign detail
        given().get("/api/collection")
                .then().statusCode(200)
                .body("total_items", equalTo(3))
                .body("items", hasSize(3));

        given().get("/api/collection/" + ownId)
                .then().statusCode(200)
                .body("owned_id", equalTo(ownId.toString()))
                .body("nickname", nullValue());

        given().get("/api/collection/" + foreignId)
                .then().statusCode(404)
                .body("error", equalTo("NOT_FOUND"));

        // PATCH nickname: set, clear with blank, set, clear with null
        given().contentType(ContentType.JSON)
                .body("{\"nickname\": \"  Snoozle's-1  \"}")
                .patch("/api/collection/" + ownId)
                .then().statusCode(200)
                .body("nickname", equalTo("Snoozle's-1"));

        given().contentType(ContentType.JSON)
                .body("{\"nickname\": \"   \"}")
                .patch("/api/collection/" + ownId)
                .then().statusCode(200)
                .body("nickname", nullValue());

        given().contentType(ContentType.JSON)
                .body("{\"nickname\": \"Buddy\"}")
                .patch("/api/collection/" + ownId)
                .then().statusCode(200)
                .body("nickname", equalTo("Buddy"));

        given().contentType(ContentType.JSON)
                .body("{\"nickname\": null}")
                .patch("/api/collection/" + ownId)
                .then().statusCode(200)
                .body("nickname", nullValue());

        // Invalid nicknames -> 400
        given().contentType(ContentType.JSON)
                .body("{\"nickname\": \"bad!@#\"}")
                .patch("/api/collection/" + ownId)
                .then().statusCode(400)
                .body("error", equalTo("VALIDATION_ERROR"));

        given().contentType(ContentType.JSON)
                .body("{\"nickname\": \"" + "a".repeat(31) + "\"}")
                .patch("/api/collection/" + ownId)
                .then().statusCode(400)
                .body("error", equalTo("VALIDATION_ERROR"));

        // Foreign monster -> 404
        given().contentType(ContentType.JSON)
                .body("{\"nickname\": \"Stolen\"}")
                .patch("/api/collection/" + foreignId)
                .then().statusCode(404)
                .body("error", equalTo("NOT_FOUND"));

        // Archive run and verify active vs run_id listing
        collectionService.archive(pid, new ArchiveRequest(runId));

        given().get("/api/collection")
                .then().statusCode(200)
                .body("total_items", equalTo(0));

        given().queryParam("run_id", runId.toString())
                .get("/api/collection")
                .then().statusCode(200)
                .body("total_items", equalTo(3))
                .body("items.status", everyItem(equalTo("archived")));
    }

    @Test
    @TestSecurity(user = "ash", roles = "player")
    @JwtSecurity(claims = @Claim(key = "sub", value = PLAYER_ID))
    void playerTokenOnInternalEndpointsIs403() {
        given().get("/internal/monsters")
                .then().statusCode(403)
                .body("error", equalTo("FORBIDDEN"));

        given().get("/internal/collections/" + PLAYER_ID + "/instances")
                .then().statusCode(403)
                .body("error", equalTo("FORBIDDEN"));
    }

    @Test
    @TestSecurity(user = "players", roles = "service")
    void serviceTokenOnPublicEndpointsIs403() {
        given().get("/api/monsters")
                .then().statusCode(403)
                .body("error", equalTo("FORBIDDEN"));

        given().get("/api/collection")
                .then().statusCode(403)
                .body("error", equalTo("FORBIDDEN"));
    }
}
