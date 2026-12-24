//! Connected accounts, webhook subscriptions, and customer profiles.

use reqwest::Method;
use serde_json::{Value, json};

use crate::{Instagram, Result};

pub const PROFILE_FIELDS: &str = "name,username,profile_pic,is_verified_user,follower_count,\
                                  is_user_follow_business,is_business_follow_user";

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

    /// Send this account's webhooks to your app. `fields`: messages, message_reactions,
    /// messaging_postbacks, messaging_referral, messaging_seen, ... . Also select them in the App
    /// Dashboard.
    pub async fn subscribe(&self, fields: &[&str]) -> Result<Value> {
        let params = json!({"subscribed_fields": fields.join(",")});
        self.request(
            Method::POST,
            &format!("{}/subscribed_apps", self.ig_id),
            params,
            None,
        )
        .await
    }

    pub async fn unsubscribe(&self) -> Result<Value> {
        let path = format!("{}/subscribed_apps", self.ig_id);
        self.request(Method::DELETE, &path, Value::Null, None).await
    }

    /// A customer, by the Instagram-scoped ID from a webhook. Meta allows it only after they
    /// message the account or tap an ice breaker or menu. `profile_pic` expires in a few days.
    /// `fields` defaults to [`PROFILE_FIELDS`].
    ///
    /// Unverified for Unified Login: Meta shows this call only for the other login types.
    pub async fn get_user_profile(&self, igsid: &str, fields: Option<&str>) -> Result<Value> {
        let params = json!({"fields": fields.unwrap_or(PROFILE_FIELDS)});
        self.request(Method::GET, igsid, params, None).await
    }
}
