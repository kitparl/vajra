package com.vajra.gatewaybff.upstream;

import java.net.http.HttpClient;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.HashMap;
import java.util.Map;
import java.util.function.Consumer;
import java.util.stream.Collectors;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import tools.jackson.databind.JsonNode;

/** One upstream: GET and POST with timeouts, 4xx passed through, everything else unavailable. */
final class UpstreamCall {

    /** Connect and read are separate budgets, so one call is at most about 1 s + timeout (4 s) for the UI's 5 s poll. */
    private static final Duration CONNECT_TIMEOUT = Duration.ofSeconds(1);

    private static final Logger log = LoggerFactory.getLogger(UpstreamCall.class);

    private final String name;
    private final RestClient client;
    /** Same upstream with the longer write read-timeout; null only if an upstream is built read-only. */
    private final RestClient writeClient;

    UpstreamCall(String name, String baseUrl, Duration timeout, Duration writeTimeout, Consumer<HttpHeaders> defaultHeaders) {
        this.name = name;
        this.client = buildClient(baseUrl, timeout, defaultHeaders);
        this.writeClient = writeTimeout == null ? null : buildClient(baseUrl, writeTimeout, defaultHeaders);
    }

    private static RestClient buildClient(String baseUrl, Duration timeout, Consumer<HttpHeaders> defaultHeaders) {
        JdkClientHttpRequestFactory factory =
                new JdkClientHttpRequestFactory(HttpClient.newBuilder()
                        .connectTimeout(timeout.compareTo(CONNECT_TIMEOUT) < 0 ? timeout : CONNECT_TIMEOUT)
                        .build());
        factory.setReadTimeout(timeout);
        return RestClient.builder()
                .baseUrl(baseUrl)
                .requestFactory(factory)
                .defaultHeaders(defaultHeaders)
                .build();
    }

    /** {@code pathTemplate} may use {@code {var}} placeholders; each {@code query} entry is sent as a query param. */
    JsonNode get(String pathTemplate, Map<String, String> pathVariables, Map<String, String> query) {
        String queryTemplate = query.keySet().stream().map(key -> key + "={" + key + "}").collect(Collectors.joining("&"));
        Map<String, String> variables = new HashMap<>(pathVariables);
        variables.putAll(query);
        return execute(client.get().uri(queryTemplate.isEmpty() ? pathTemplate : pathTemplate + "?" + queryTemplate, variables)).body();
    }

    /** The body is sent as given. One attempt only: a write is never retried here. Retrying is the caller's call: core's orders carry an idempotency key, risk's kill-switch is idempotent. */
    UpstreamResult post(String pathTemplate, Map<String, String> pathVariables, Map<String, String> headers, String body) {
        if (writeClient == null) {
            throw new IllegalStateException("upstream " + name + " is read-only");
        }
        RestClient.RequestBodySpec request = writeClient.post().uri(pathTemplate, pathVariables).contentType(MediaType.APPLICATION_JSON);
        headers.forEach(request::header);
        return execute(body == null ? request : request.body(body));
    }

    private UpstreamResult execute(RestClient.RequestHeadersSpec<?> request) {
        try {
            ResponseEntity<JsonNode> response = request
                    .retrieve()
                    .onStatus(status -> status.is4xxClientError(), (req, res) -> {
                        int code = res.getStatusCode().value();
                        if (code == 401 || code == 403) {
                            // our credentials to the upstream are wrong; the UI must not read this as "not logged in"
                            log.warn("Upstream {} refused the gateway with {}", name, code);
                            throw new UpstreamUnavailableException(name, null);
                        }
                        throw new UpstreamRejectedException(
                                res.getStatusCode(), new String(res.getBody().readAllBytes(), StandardCharsets.UTF_8));
                    })
                    .onStatus(status -> status.is5xxServerError(), (req, res) -> {
                        throw new UpstreamUnavailableException(name, null);
                    })
                    .toEntity(JsonNode.class);
            JsonNode body = response.getBody();
            if (body == null || body.isNull()) {
                throw new UpstreamUnavailableException(name, null);
            }
            return new UpstreamResult(response.getStatusCode().value(), body);
        } catch (RestClientException e) {
            throw new UpstreamUnavailableException(name, e);
        }
    }

    /** Upstream 2xx status and its JSON body. */
    record UpstreamResult(int status, JsonNode body) {}
}
