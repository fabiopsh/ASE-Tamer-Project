package it.unipi.ase.tamer.players.security;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import io.quarkus.security.ForbiddenException;
import io.quarkus.security.identity.SecurityIdentity;
import jakarta.ws.rs.container.ContainerRequestContext;
import jakarta.ws.rs.core.UriInfo;
import java.util.Set;
import org.eclipse.microprofile.jwt.JsonWebToken;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

/** Verifies per-route audience and role enforcement in {@link AccessPolicyFilter}. */
class AccessPolicyFilterTest {

    private AccessPolicy policy;

    @BeforeEach
    void setUp() {
        policy = new AccessPolicy();
        policy.init();
    }

    @Test
    void playerRouteAcceptsTamerApiAudienceAndRejectsTamerInternal() {
        AccessPolicyFilter allowed = filterWithJwt(Set.of("player"), Set.of("tamer-api"), "raw.jwt.token");
        assertDoesNotThrow(() -> allowed.enforce(request("GET", "/api/players/me")));

        AccessPolicyFilter wrongAud = filterWithJwt(Set.of("player"), Set.of("tamer-internal"), "raw.jwt.token");
        assertThrows(ForbiddenException.class, () -> wrongAud.enforce(request("GET", "/api/players/me")));

        AccessPolicyFilter emptyAud = filterWithJwt(Set.of("player"), Set.of(), "raw.jwt.token");
        assertThrows(ForbiddenException.class, () -> emptyAud.enforce(request("GET", "/api/players/me")));
    }

    @Test
    void internalRouteAcceptsTamerInternalAudienceAndRejectsTamerApi() {
        AccessPolicyFilter allowed = filterWithJwt(Set.of("service"), Set.of("tamer-internal"), "raw.jwt.token");
        assertDoesNotThrow(() -> allowed.enforce(request("POST", "/internal/players")));

        AccessPolicyFilter wrongAud = filterWithJwt(Set.of("service"), Set.of("tamer-api"), "raw.jwt.token");
        assertThrows(ForbiddenException.class, () -> wrongAud.enforce(request("POST", "/internal/players")));
    }

    @Test
    void wrongRoleIsStillRejectedEvenWithMatchingAudience() {
        AccessPolicyFilter filter = filterWithJwt(Set.of("service"), Set.of("tamer-api"), "raw.jwt.token");
        assertThrows(ForbiddenException.class, () -> filter.enforce(request("GET", "/api/players/me")));
    }

    @Test
    void testSecurityMockWithoutRawTokenRemainsCompatible() {
        AccessPolicyFilter mockFilter = filterWithJwt(Set.of("player"), null, null);
        assertDoesNotThrow(() -> mockFilter.enforce(request("GET", "/api/players/me")));
    }

    private AccessPolicyFilter filterWithJwt(Set<String> roles, Set<String> audience, String rawToken) {
        JsonWebToken jwt = mock(JsonWebToken.class);
        when(jwt.getRawToken()).thenReturn(rawToken);
        when(jwt.getAudience()).thenReturn(audience);

        SecurityIdentity identity = mock(SecurityIdentity.class);
        when(identity.isAnonymous()).thenReturn(false);
        when(identity.getRoles()).thenReturn(roles);
        when(identity.getPrincipal()).thenReturn(jwt);

        AccessPolicyFilter filter = new AccessPolicyFilter();
        filter.policy = policy;
        filter.identity = identity;
        return filter;
    }

    private static ContainerRequestContext request(String method, String path) {
        UriInfo uri = mock(UriInfo.class);
        when(uri.getPath()).thenReturn(path);
        ContainerRequestContext ctx = mock(ContainerRequestContext.class);
        when(ctx.getMethod()).thenReturn(method);
        when(ctx.getUriInfo()).thenReturn(uri);
        return ctx;
    }
}
