package it.unipi.ase.tamer.encounters.security;

import io.quarkus.security.ForbiddenException;
import io.quarkus.security.UnauthorizedException;
import io.quarkus.security.identity.SecurityIdentity;
import jakarta.inject.Inject;
import jakarta.ws.rs.Priorities;
import jakarta.ws.rs.container.ContainerRequestContext;
import java.util.Optional;
import java.util.Set;
import org.eclipse.microprofile.jwt.JsonWebToken;
import org.jboss.resteasy.reactive.server.ServerRequestFilter;

/**
 * Enforces {@link AccessPolicy} on every matched business endpoint after JWT authentication and
 * before bean validation / resource execution (INFRA-10).
 * Reference implementation: copied verbatim (apart from the package) into every service.
 */
public class AccessPolicyFilter {

    private static final String ROLE_PLAYER = "player";
    private static final String ROLE_SERVICE = "service";
    private static final String AUDIENCE_API = "tamer-api";
    private static final String AUDIENCE_INTERNAL = "tamer-internal";

    @Inject
    AccessPolicy policy;

    @Inject
    SecurityIdentity identity;

    @ServerRequestFilter(priority = Priorities.AUTHORIZATION)
    public void enforce(ContainerRequestContext request) {
        String rawPath = request.getUriInfo().getPath();
        if (rawPath == null) {
            return;
        }
        String path = rawPath.startsWith("/") ? rawPath : "/" + rawPath;
        // Quarkus management endpoints and test-only /probe routes are outside the business policy
        if (path.startsWith("/q/") || path.startsWith("/probe/") || "/probe".equals(path)) {
            return;
        }
        Optional<AccessPolicy.CompiledRule> matched = policy.match(request.getMethod(), path);
        if (matched.isEmpty()) {
            // Fail closed: a newly mapped business endpoint without a policy rule is never implicitly public
            if (identity.isAnonymous()) {
                throw new UnauthorizedException("Missing, invalid or expired token.");
            }
            throw new ForbiddenException("Endpoint not permitted by access policy.");
        }
        AccessPolicy.CompiledRule rule = matched.get();
        if (!rule.isRoleProtected()) {
            return;
        }
        if (identity.isAnonymous()) {
            throw new UnauthorizedException("Missing, invalid or expired token.");
        }
        if (!rule.allowsAnyRole(identity.getRoles())) {
            throw new ForbiddenException("Insufficient role for operation.");
        }
        // Per-route audience binding (defense in depth alongside gateway AuthorizeResource).
        // Real bearer JWTs carry a non-null rawToken; @TestSecurity/@JwtSecurity mocks without
        // an explicit aud claim leave rawToken null.
        if (identity.getPrincipal() instanceof JsonWebToken jwt && jwt.getRawToken() != null) {
            if (!audienceMatches(rule, jwt.getAudience())) {
                throw new ForbiddenException("Token audience not permitted for operation.");
            }
        }
    }

    static boolean audienceMatches(AccessPolicy.CompiledRule rule, Set<String> audience) {
        if (audience == null || audience.isEmpty()) {
            return false;
        }
        if (rule.roles().contains(ROLE_PLAYER) && audience.contains(AUDIENCE_API)) {
            return true;
        }
        if (rule.roles().contains(ROLE_SERVICE) && audience.contains(AUDIENCE_INTERNAL)) {
            return true;
        }
        return false;
    }
}
