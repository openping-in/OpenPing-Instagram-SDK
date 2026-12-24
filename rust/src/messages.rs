//! Messages and sender actions.
//!
//! Meta documents POST /<IG_ID>/messages for Unified Login and says most bodies stay the same,
//! but shows the bodies themselves only for the other login types.

use std::time::Duration;

use reqwest::Method;
use serde_json::{Value, json};

use crate::{Instagram, Result};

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
}
