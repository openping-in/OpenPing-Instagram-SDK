//! Connected accounts, webhook subscriptions, and customer profiles.

use reqwest::Method;
use serde_json::{Value, json};

use crate::{Instagram, Result};

impl Instagram {
    /// The Instagram professional accounts the client shared; one token covers them all.
    /// `fields` defaults to id,username.
    pub async fn list_accounts(
        &self,
        fields: Option<&str>,
        limit: Option<u32>,
        after: Option<&str>,
    ) -> Result<Value> {
        let params =
            json!({"fields": fields.unwrap_or("id,username"), "limit": limit, "after": after});
        self.request(Method::GET, "me/assigned_instagram_accounts", params, None)
            .await
    }
}
