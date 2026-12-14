package it.unipi.ase.tamer.encounters.client;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import java.util.UUID;

/** Pre-run state returned by {@code GET /internal/players/{pid}}. */
@JsonIgnoreProperties(ignoreUnknown = true)
public record PlayerProfile(UUID playerId, UUID currentRunId, boolean startersChosen) {
}
