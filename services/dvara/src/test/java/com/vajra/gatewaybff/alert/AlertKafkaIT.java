package com.vajra.gatewaybff.alert;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.doThrow;

import com.google.protobuf.Any;
import com.vajra.contracts.common.v1.EventEnvelope;
import com.vajra.contracts.events.v1.AlertRaised;
import com.vajra.contracts.events.v1.AlertSeverity;
import com.vajra.gatewaybff.TestDatabase;
import ch.qos.logback.classic.Level;
import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;
import java.util.List;
import java.util.Map;
import java.util.concurrent.TimeUnit;
import java.util.function.BooleanSupplier;
import org.apache.kafka.clients.admin.AdminClient;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerConfig;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.serialization.ByteArraySerializer;
import org.apache.kafka.common.serialization.StringSerializer;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.dao.TransientDataAccessResourceException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.kafka.KafkaContainer;
import org.testcontainers.postgresql.PostgreSQLContainer;
import org.testcontainers.utility.DockerImageName;

/** The alert.raised consumer against real Kafka and Postgres. */
@Testcontainers
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
class AlertKafkaIT {

    @Container
    static final PostgreSQLContainer POSTGRES = TestDatabase.create();

    @Container
    static final KafkaContainer KAFKA = new KafkaContainer(
            DockerImageName.parse(TestDatabase.kafkaImage()).asCompatibleSubstituteFor("apache/kafka"));

    private static KafkaProducer<String, byte[]> producer;

    @DynamicPropertySource
    static void properties(DynamicPropertyRegistry registry) {
        TestDatabase.registerAsServiceRole(POSTGRES, registry);
        registry.add("KAFKA_BOOTSTRAP", KAFKA::getBootstrapServers);
        registry.add("vajra.alert.watch-interval", () -> "PT1H");
    }

    @Autowired
    JdbcTemplate jdbc;

    @MockitoSpyBean
    AlertRepository repository;

    @BeforeAll
    static void topic() throws Exception {
        try (AdminClient admin = AdminClient.create(Map.<String, Object>of(
                "bootstrap.servers", KAFKA.getBootstrapServers()))) {
            admin.createTopics(List.of(new NewTopic("alert.raised", 1, (short) 1))).all().get();
        }
        producer = new KafkaProducer<>(Map.<String, Object>of(
                ProducerConfig.BOOTSTRAP_SERVERS_CONFIG, KAFKA.getBootstrapServers(),
                ProducerConfig.KEY_SERIALIZER_CLASS_CONFIG, StringSerializer.class,
                ProducerConfig.VALUE_SERIALIZER_CLASS_CONFIG, ByteArraySerializer.class));
    }

    @AfterAll
    static void stop() {
        producer.close();
    }

    @Test
    void dbFailureDoesNotCommitAlert() throws Exception {
        doThrow(new TransientDataAccessResourceException("db down")).doCallRealMethod()
                .when(repository).insert(any(), any(), any(), any(), any(), any());

        produce("DB_FAIL_TEST", "evt-db-fail");

        until(30, () -> count("DB_FAIL_TEST") >= 1);
        Thread.sleep(1500);
        assertThat(count("DB_FAIL_TEST")).isEqualTo(1);
    }

    @Test
    void alertProducedBeforeConsumerAssignedIsStillStored() throws Exception {
        produce("EARLY", "evt-early");

        until(30, () -> count("EARLY") == 1);
    }

    @Test
    void outOfRangeTimestampSkipped() throws Exception {
        produce("BAD_TS_FAR", "evt-ts-1", "m", Long.MAX_VALUE);
        produce("BAD_TS_YEAR", "evt-ts-2", "m", 1_000_000_000_000L);
        produce("AFTER_BAD_TS", "evt-ts-3", "m", 1_700_000_000L);

        until(30, () -> count("AFTER_BAD_TS") == 1);
        assertThat(count("BAD_TS_FAR")).isZero();
        assertThat(count("BAD_TS_YEAR")).isZero();
    }

    @Test
    void nulCharactersStripped() throws Exception {
        produce("NUL_TEST", "evt-nul", "bro\u0000ken text", 1_700_000_000L);

        until(30, () -> count("NUL_TEST") == 1);
        assertThat(jdbc.queryForObject("select message from alert where code = 'NUL_TEST'", String.class))
                .isEqualTo("broken text");
    }

    @Test
    void nonRetryableStorageErrorSkippedAndLogged() throws Exception {
        ListAppender<ILoggingEvent> logs = new ListAppender<>();
        logs.start();
        Logger logger = (Logger) LoggerFactory.getLogger(AlertKafkaConfig.class);
        logger.addAppender(logs);
        try {
            doThrow(new DataIntegrityViolationException("bad row")).doCallRealMethod()
                    .when(repository).insert(any(), any(), any(), any(), any(), any());

            produce("POISON", "evt-poison", "m", 1_700_000_000L);
            produce("AFTER_POISON", "evt-after", "m", 1_700_000_000L);

            until(30, () -> count("AFTER_POISON") == 1);
            assertThat(count("POISON")).isZero();
            assertThat(logs.list).anyMatch(e -> e.getLevel() == Level.ERROR
                    && e.getFormattedMessage().contains("evt-poison")
                    && e.getFormattedMessage().contains("alert.raised"));
        } finally {
            logger.detachAppender(logs);
        }
    }

    private int count(String code) {
        return jdbc.queryForObject("select count(*) from alert where code = ?", Integer.class, code);
    }

    private static void produce(String code, String eventId) {
        produce(code, eventId, "m", 0);
    }

    private static void produce(String code, String eventId, String message, long seconds) {
        AlertRaised.Builder builder = AlertRaised.newBuilder().setSeverity(AlertSeverity.ALERT_SEVERITY_WARN)
                .setSource("core").setCode(code).setMessage(message);
        if (seconds != 0) {
            builder.setOccurredAt(com.google.protobuf.Timestamp.newBuilder().setSeconds(seconds));
        }
        AlertRaised alert = builder.build();
        EventEnvelope envelope = EventEnvelope.newBuilder().setEventId(eventId).setEventType("alert.raised")
                .setProducer("core-service").setPayload(Any.pack(alert)).build();
        producer.send(new ProducerRecord<>("alert.raised", code, envelope.toByteArray()));
        producer.flush();
    }

    private static void until(int seconds, BooleanSupplier condition) throws InterruptedException {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(seconds);
        while (!condition.getAsBoolean()) {
            if (System.nanoTime() > deadline) {
                throw new AssertionError("condition not met within " + seconds + "s");
            }
            Thread.sleep(200);
        }
    }
}
