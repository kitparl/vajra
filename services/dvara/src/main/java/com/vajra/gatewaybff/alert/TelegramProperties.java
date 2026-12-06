package com.vajra.gatewaybff.alert;

import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;

/**
 * {@code vajra.telegram.*}: where WARN and CRITICAL alerts are sent. Alerts go out only when both {@code botToken}
 * (TELEGRAM_BOT_TOKEN) and {@code chatId} (TELEGRAM_CHAT_ID) are set. The token is a secret and is never logged. The
 * Telegram host is deliberately not a property: configuration must never be able to redirect the token elsewhere.
 */
@ConfigurationProperties("vajra.telegram")
public record TelegramProperties(@DefaultValue("") String botToken, @DefaultValue("") String chatId) {

    public boolean enabled() {
        return !botToken.isBlank() && !chatId.isBlank();
    }

    @Override
    public String toString() {
        return "TelegramProperties[enabled=" + enabled() + "]";
    }
}
