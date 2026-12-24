//! Messages and sender actions.
//!
//! Meta documents POST /<IG_ID>/messages for Unified Login and says most bodies stay the same,
//! but shows the bodies themselves only for the other login types.

use std::time::Duration;

use reqwest::Method;
use serde_json::{Value, json};

use crate::{Instagram, Result};

/// Meta fetches the file while the call waits, and gives up on a video only after 75 seconds.
pub const MEDIA_TIMEOUT: Duration = Duration::from_secs(90);

/// `reply_to` (a message ID) is unverified for Unified Login.
#[derive(Debug, Clone, Default)]
pub struct SendOptions {
    pub reply_to: Option<String>,
    pub timeout: Option<Duration>,
}

impl Instagram {
    /// Send any message: `message` is Meta's object as-is, `to` the customer's Instagram-scoped
    /// ID. Returns {recipient_id, message_id}. Meta accepts it only while the messaging window is
    /// open, usually 24 hours from the customer's last message.
    pub async fn send(&self, to: &str, message: Value, options: SendOptions) -> Result<Value> {
        let mut payload = json!({"recipient": {"id": to}, "message": message});
        if let Some(mid) = options.reply_to {
            payload["reply_to"] = json!({"mid": mid});
        }
        self.post_message(payload, options.timeout).await
    }

    async fn post_message(&self, payload: Value, timeout: Option<Duration>) -> Result<Value> {
        let path = format!("{}/messages", self.ig_id);
        self.call_graph(Method::POST, &path, Value::Null, Some(payload), timeout)
            .await
    }

    /// Text or a link, at most 1,000 bytes of UTF-8 (not characters).
    pub async fn send_text(&self, to: &str, text: &str, options: SendOptions) -> Result<Value> {
        self.send(to, json!({"text": text}), options).await
    }

    /// `kind`: image (png, jpeg; 8 MB), video (mp4, ogg, avi, mov, webm), audio (aac, m4a, wav,
    /// mp4), or file (pdf), each of the last three up to 25 MB. Meta downloads `url`, so it must
    /// be public. The timeout defaults to [`MEDIA_TIMEOUT`].
    ///
    /// Unverified for Unified Login: Meta shows this body only for the other login types.
    pub async fn send_media(
        &self,
        to: &str,
        kind: &str,
        url: &str,
        mut options: SendOptions,
    ) -> Result<Value> {
        options.timeout.get_or_insert(MEDIA_TIMEOUT);
        let message = json!({"attachment": {"type": kind, "payload": {"url": url}}});
        self.send(to, message, options).await
    }

    async fn sender_action(&self, to: &str, action: &str) -> Result<Value> {
        // Meta rejects a sender action that shares a request with a message.
        self.post_message(
            json!({"recipient": {"id": to}, "sender_action": action}),
            None,
        )
        .await
    }

    /// Show the customer's latest message as seen.
    ///
    /// Unverified for Unified Login: Meta shows this call only for the other login types.
    pub async fn mark_seen(&self, to: &str) -> Result<Value> {
        self.sender_action(to, "mark_seen").await
    }

    /// Show or hide the typing indicator.
    ///
    /// Unverified for Unified Login: Meta shows this call only for the other login types.
    pub async fn set_typing(&self, to: &str, on: bool) -> Result<Value> {
        self.sender_action(to, if on { "typing_on" } else { "typing_off" })
            .await
    }
}
