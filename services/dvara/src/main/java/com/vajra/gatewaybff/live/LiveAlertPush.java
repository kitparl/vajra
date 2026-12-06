package com.vajra.gatewaybff.live;

import com.vajra.gatewaybff.alert.Alert;
import com.vajra.gatewaybff.alert.AlertListener;
import org.springframework.stereotype.Component;

/** Pushes every stored alert to the open sockets. */
@Component
class LiveAlertPush implements AlertListener {

    private final LiveHub hub;
    private final LiveMessages messages;

    LiveAlertPush(LiveHub hub, LiveMessages messages) {
        this.hub = hub;
        this.messages = messages;
    }

    @Override
    public void onAlert(Alert alert) {
        hub.broadcast(messages.alert(alert));
    }
}
