package com.vajra.coreservice.alert;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.google.protobuf.InvalidProtocolBufferException;
import com.vajra.contracts.common.v1.EventEnvelope;
import com.vajra.contracts.events.v1.AlertRaised;
import com.vajra.contracts.events.v1.AlertSeverity;
import com.vajra.coreservice.audit.AuditEventRepository;
import com.vajra.coreservice.audit.AuditWriter;
import com.vajra.coreservice.audit.OutboxPublisher;
import com.vajra.coreservice.testsupport.MutableClock;
import com.vajra.coreservice.testsupport.TestDatabase;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.Properties;
import java.util.UUID;
import javax.sql.DataSource;
import org.apache.kafka.clients.admin.AdminClient;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.consumer.ConsumerConfig;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.producer.ProducerConfig;
import org.apache.kafka.common.serialization.ByteArrayDeserializer;
import org.apache.kafka.common.serialization.ByteArraySerializer;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.kafka.core.DefaultKafkaProducerFactory;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.transaction.support.TransactionTemplate;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.kafka.KafkaContainer;
import org.testcontainers.postgresql.PostgreSQLContainer;
import org.testcontainers.utility.DockerImageName;

@Testcontainers
class AlertOutboxIT {

    private static final String TOPIC = "alert.raised";

    @Container
    static final PostgreSQLContainer POSTGRES = TestDatabase.create();

    @Container
    static final KafkaContainer KAFKA = new KafkaContainer(DockerImageName.parse(TestDatabase.kafkaImage())
            .asCompatibleSubstituteFor("apache/kafka"));

    static JdbcClient jdbc;
    static MutableClock clock;
    static AlertPublisher alerts;
    static AuditEventRepository repository;
    static TransactionTemplate tx;

    @BeforeAll
    static void setUp() throws Exception {
        DataSource dataSource = TestDatabase.migratedDataSource(POSTGRES);
        jdbc = JdbcClient.create(dataSource);
        repository = new AuditEventRepository(jdbc);
        clock = new MutableClock(Instant.parse("2026-12-05T10:00:00Z"));
        tx = new TransactionTemplate(new DataSourceTransactionManager(dataSource));
        alerts = new AlertPublisher(new AuditWriter(jdbc, clock), tx, clock);
        try (AdminClient admin = AdminClient.create(Map.<String, Object>of("bootstrap.servers", KAFKA.getBootstrapServers()))) {
            admin.createTopics(List.of(new NewTopic(TOPIC, 1, (short) 1))).all().get();
        }
    }

    @BeforeEach
    void clean() {
        jdbc.sql("delete from audit_event").update();
    }

    @Test
    void alertWrittenInSameTransactionAsCause() {
        tx.executeWithoutResult(s -> alerts.raise(AlertCode.STALE_SIGNAL, "signal rejected"));
        assertThat(alertRows()).isEqualTo(1);

        assertThatThrownBy(() -> tx.executeWithoutResult(s -> {
            alerts.raise(AlertCode.ORDER_STUCK_UNKNOWN, "order stuck");
            throw new IllegalStateException("cause rolls back");
        })).hasMessage("cause rolls back");

        assertThat(alertRows()).isEqualTo(1);
        assertThat(jdbc.sql("select count(*) from audit_event where event_key = 'ORDER_STUCK_UNKNOWN'")
                .query(Long.class).single()).isZero();
    }

    @Test
    void throttledAlertCommitsInItsOwnTransaction() {
        assertThat(alerts.raiseThrottled(AlertCode.VENUE_AUTH_FAILED, "DELTA_TESTNET", "bad key", Duration.ofMinutes(5)))
                .isTrue();
        assertThat(alerts.raiseThrottled(AlertCode.VENUE_AUTH_FAILED, "DELTA_TESTNET", "bad key", Duration.ofMinutes(5)))
                .isFalse();

        assertThat(alertRows()).isEqualTo(1);
    }

    @Test
    void alertPublishedToTopicWithEnvelope() throws InvalidProtocolBufferException {
        tx.executeWithoutResult(s -> alerts.raise(AlertCode.RECONCILE_MISMATCH, "Reconcile found 2 mismatch(es)"));

        assertThat(publisher().publishBatch()).isEqualTo(1);

        ConsumerRecord<String, byte[]> record = consumeOne();
        assertThat(record.key()).isEqualTo("RECONCILE_MISMATCH");
        EventEnvelope envelope = EventEnvelope.parseFrom(record.value());
        assertThat(envelope.getEventType()).isEqualTo("alert.raised");
        assertThat(envelope.getProducer()).isEqualTo("core-service");
        AlertRaised alert = envelope.getPayload().unpack(AlertRaised.class);
        assertThat(alert.getSeverity()).isEqualTo(AlertSeverity.ALERT_SEVERITY_WARN);
        assertThat(alert.getSource()).isEqualTo("core");
        assertThat(alert.getCode()).isEqualTo("RECONCILE_MISMATCH");
        assertThat(alert.getMessage()).isEqualTo("Reconcile found 2 mismatch(es)");
        assertThat(alert.getOccurredAt().getSeconds()).isEqualTo(clock.instant().getEpochSecond());
    }

    private static long alertRows() {
        return jdbc.sql("select count(*) from audit_event where event_type = 'alert.raised'").query(Long.class).single();
    }

    private static OutboxPublisher publisher() {
        Map<String, Object> config = Map.of(
                ProducerConfig.BOOTSTRAP_SERVERS_CONFIG, KAFKA.getBootstrapServers(),
                ProducerConfig.KEY_SERIALIZER_CLASS_CONFIG, StringSerializer.class,
                ProducerConfig.VALUE_SERIALIZER_CLASS_CONFIG, ByteArraySerializer.class,
                ProducerConfig.ACKS_CONFIG, "all");
        KafkaTemplate<String, byte[]> template = new KafkaTemplate<>(new DefaultKafkaProducerFactory<>(config));
        return new OutboxPublisher(repository, template, java.time.Clock.systemUTC(), 100);
    }

    private static ConsumerRecord<String, byte[]> consumeOne() {
        Properties props = new Properties();
        props.put(ConsumerConfig.BOOTSTRAP_SERVERS_CONFIG, KAFKA.getBootstrapServers());
        props.put(ConsumerConfig.GROUP_ID_CONFIG, "it-" + UUID.randomUUID());
        props.put(ConsumerConfig.AUTO_OFFSET_RESET_CONFIG, "earliest");
        props.put(ConsumerConfig.KEY_DESERIALIZER_CLASS_CONFIG, StringDeserializer.class);
        props.put(ConsumerConfig.VALUE_DESERIALIZER_CLASS_CONFIG, ByteArrayDeserializer.class);
        try (KafkaConsumer<String, byte[]> consumer = new KafkaConsumer<>(props)) {
            consumer.subscribe(List.of(TOPIC));
            long deadline = System.nanoTime() + Duration.ofSeconds(20).toNanos();
            while (System.nanoTime() < deadline) {
                for (ConsumerRecord<String, byte[]> record : consumer.poll(Duration.ofMillis(500))) {
                    return record;
                }
            }
        }
        throw new AssertionError("no record on " + TOPIC);
    }
}
