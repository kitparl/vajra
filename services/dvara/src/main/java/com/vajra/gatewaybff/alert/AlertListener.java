package com.vajra.gatewaybff.alert;

/**
 * Called after an alert is stored. A failing listener never affects the others or the stored alert.
 *
 * <p>Listeners run on the Kafka consumer thread or the risk watcher thread, one after another. They must return
 * quickly and must not block: slow work (for example a Telegram call) has to be handed to the listener's own executor.
 */
public interface AlertListener {

    void onAlert(Alert alert);
}
