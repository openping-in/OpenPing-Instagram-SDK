//! Async client for Instagram messaging: the Instagram API with Unified Login (Graph API).
//!
//! The Rust port of the `openping-instagram` Python package; same endpoints, same behaviour.
//! Docs: <https://developers.facebook.com/documentation/instagram-platform/llms.txt>
//! Anything not wrapped here: [`Instagram::request`].

use std::fmt;
use std::time::Duration;

use hmac::{Hmac, Mac};
use reqwest::{Method, Url, redirect};
use serde_json::{Value, json};
use sha2::Sha256;

mod account;
mod messages;

pub use account::PROFILE_FIELDS;
pub use bytes::Bytes;
pub use messages::{MEDIA_TIMEOUT, SendOptions};
pub use serde_json;

pub const GRAPH_URL: &str = "https://graph.facebook.com";
pub const DEFAULT_GRAPH_VERSION: &str = "v27.0";

/// Webhook attachment URLs live here (`https://lookaside.fbsbx.com/ig_messaging_cdn/...`); the
/// access token is never sent to any other host.
pub const MEDIA_HOSTS: [&str; 1] = [".fbsbx.com"];

/// Throttling: Meta refused the call, so nothing was sent. 368 (temporary policy block) is left
/// out on purpose: resending into it prolongs the block. See
/// <https://developers.facebook.com/docs/graph-api/guides/error-handling>,
/// <https://developers.facebook.com/docs/graph-api/overview/rate-limiting>, and
/// <https://developers.facebook.com/documentation/business-messaging/messenger-platform/error-codes>.
pub const RETRYABLE_CODES: [i64; 6] = [4, 17, 341, 613, 80002, 80006];

/// "Unknown" and "service" errors. Meta documents code 1 coming back for messages that were
/// delivered (subcode 1357046), so after a write these don't prove that nothing was sent.
pub const UNCERTAIN_CODES: [i64; 2] = [1, 2];

pub type Result<T> = std::result::Result<T, Error>;

/// A non-2xx response, a 200 carrying an `error` object, or no response at all.
///
/// `retryable`: sending the same request again is safe and may succeed (connection never made,
/// 429, a throttling code, or any temporary failure of a read). `maybe_sent`: a write went out
/// and its outcome is unknown (no answer, 5xx, or an unknown error), so a message may have been
/// delivered; don't resend it blindly. Never both.
#[derive(Debug, Clone)]
pub struct Error {
    pub status: u16,
    pub payload: Value,
    pub code: Option<i64>,
    pub subcode: Option<i64>,
    pub title: Option<String>,
    pub message: String,
    pub retryable: bool,
    pub maybe_sent: bool,
}

/// (retryable, maybe_sent)
fn classify(status: u16, code: Option<i64>, transient: bool, method: &Method) -> (bool, bool) {
    if status == 429 || code.is_some_and(|c| RETRYABLE_CODES.contains(&c)) {
        return (true, false);
    }
    if status >= 500 || code.is_some_and(|c| UNCERTAIN_CODES.contains(&c)) {
        let read = method == Method::GET;
        return (read, !read);
    }
    (transient, false)
}

impl Error {
    /// `retryable` overrides the classification for errors that never reached Meta.
    fn new(status: u16, payload: Value, method: &Method, retryable: Option<bool>) -> Self {
        let error = payload.get("error").cloned().unwrap_or_default();
        let code = error.get("code").and_then(Value::as_i64);
        let text = |key: &str| {
            error
                .get(key)
                .and_then(Value::as_str)
                .filter(|s| !s.is_empty())
                .map(str::to_owned)
        };
        let transient = error.get("is_transient") == Some(&Value::Bool(true));
        let (retryable, maybe_sent) =
            retryable.map_or_else(|| classify(status, code, transient, method), |r| (r, false));
        Self {
            status,
            code,
            subcode: error.get("error_subcode").and_then(Value::as_i64),
            title: text("error_user_title"),
            // error_user_msg is the human-readable one; `message` is the generic fallback.
            message: text("error_user_msg")
                .or_else(|| text("message"))
                .unwrap_or_else(|| "Instagram API request failed".into()),
            retryable,
            maybe_sent,
            payload,
        }
    }

    pub fn detail(&self) -> Value {
        json!({"message": self.message, "title": self.title, "code": self.code,
               "subcode": self.subcode, "retryable": self.retryable, "maybe_sent": self.maybe_sent})
    }
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.message)
    }
}

impl std::error::Error for Error {}

fn fail(message: &str) -> Error {
    Error::new(
        502,
        json!({"error": {"message": message}}),
        &Method::GET,
        Some(false),
    )
}

fn unreached(err: reqwest::Error, method: &Method) -> Error {
    // Neither a refused connection nor an unbuildable request sent anything.
    let unsent = (err.is_connect() || err.is_builder()).then_some(err.is_connect());
    // without_url: the query may carry appsecret_proof or client_secret.
    let message = format!("Could not reach the Graph API: {}", err.without_url());
    Error::new(502, json!({"error": {"message": message}}), method, unsent)
}

async fn parse(response: reqwest::Response, method: &Method) -> Result<Value> {
    let status = response.status().as_u16();
    let body = response.bytes().await.map_err(|e| unreached(e, method))?;
    // Non-object bodies (e.g. from a proxy) count as empty so they can't escape Error.
    let payload = match serde_json::from_slice::<Value>(&body) {
        Ok(Value::Object(map)) => Value::Object(map),
        _ => json!({}),
    };
    // 3xx too: redirects aren't followed, and an unsent message must not look sent.
    if status >= 300 || payload.get("error").is_some() {
        return Err(Error::new(status, payload, method, None));
    }
    Ok(payload)
}

fn hmac_hex(key: &str, data: &[u8]) -> String {
    let mut mac =
        Hmac::<Sha256>::new_from_slice(key.as_bytes()).expect("HMAC takes any key length");
    mac.update(data);
    mac.finalize()
        .into_bytes()
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect()
}

fn constant_time_eq(a: &[u8], b: &[u8]) -> bool {
    a.len() == b.len() && a.iter().zip(b).fold(0u8, |acc, (x, y)| acc | (x ^ y)) == 0
}

/// Check a webhook's `X-Hub-Signature-256` header against the raw request body. Use the Meta
/// app's secret, not the Instagram app's.
pub fn verify_signature(app_secret: &str, body: &[u8], signature_header: Option<&str>) -> bool {
    // An empty secret would accept a signature anyone can compute.
    match signature_header {
        Some(header) if !app_secret.is_empty() => {
            let expected = format!("sha256={}", hmac_hex(app_secret, body));
            constant_time_eq(expected.as_bytes(), header.as_bytes())
        }
        _ => false,
    }
}

/// Webhook setup handshake: the `hub.challenge` to echo back, or None to reject (403).
pub fn verify_challenge(
    mode: Option<&str>,
    token: Option<&str>,
    challenge: Option<&str>,
    verify_token: &str,
) -> Option<String> {
    let ok = !verify_token.is_empty()
        && mode == Some("subscribe")
        && constant_time_eq(token.unwrap_or("").as_bytes(), verify_token.as_bytes());
    ok.then(|| challenge.unwrap_or("").to_owned())
}

/// Unified Login: trade the code Meta sent to your redirect URL for the client's Business
/// Integration System User token. Use the Meta app's ID and secret, not the Instagram app's.
///
/// Meta's Unified Login guide omits `redirect_uri`, but its manual login flow guide requires it;
/// pass the same URL the login used if Meta rejects the code without it.
pub async fn exchange_code(
    code: &str,
    app_id: &str,
    app_secret: &str,
    redirect_uri: Option<&str>,
    graph_version: &str,
) -> Result<String> {
    let params = json!({"client_id": app_id, "client_secret": app_secret, "code": code,
                        "redirect_uri": redirect_uri});
    exchange(
        &format!("{GRAPH_URL}/{graph_version}/oauth/access_token"),
        params,
    )
    .await
}

async fn exchange(url: &str, params: Value) -> Result<String> {
    let response = http_client()
        .get(url)
        .query(&query(params))
        .timeout(Duration::from_secs(30))
        .send()
        .await
        .map_err(|e| unreached(e, &Method::GET))?;
    let payload = parse(response, &Method::GET).await?;
    match payload.get("access_token").and_then(Value::as_str) {
        Some(token) if !token.is_empty() => Ok(token.to_owned()),
        _ => Err(fail("Meta returned no access token")),
    }
}

/// Query string from a JSON object; Graph expects arrays and objects in it as JSON.
fn query(values: Value) -> Vec<(String, String)> {
    let Value::Object(map) = values else {
        return Vec::new();
    };
    map.into_iter()
        .filter_map(|(k, v)| match v {
            Value::Null => None,
            Value::String(s) => Some((k, s)),
            other => Some((k, other.to_string())),
        })
        .collect()
}

fn http_client() -> reqwest::Client {
    reqwest::Client::builder()
        .redirect(redirect::Policy::none())
        .connect_timeout(Duration::from_secs(10))
        .build()
        .expect("TLS backend is available")
}

/// One access token. Cheap to clone; clone and set `ig_id` to act on another account the token
/// covers with the same client.
#[derive(Clone)]
pub struct Instagram {
    access_token: String,
    ig_id: String,
    graph_url: String,
    graph_version: String,
    timeout: Duration,
    client: reqwest::Client,
    appsecret_proof: Option<String>,
}

impl Instagram {
    pub fn new(access_token: impl Into<String>) -> Self {
        Self {
            access_token: access_token.into(),
            ig_id: String::new(),
            graph_url: GRAPH_URL.into(),
            graph_version: DEFAULT_GRAPH_VERSION.into(),
            timeout: Duration::from_secs(30),
            client: http_client(),
            appsecret_proof: None,
        }
    }

    /// The Instagram professional account for methods that act on one.
    pub fn ig_id(mut self, ig_id: impl Into<String>) -> Self {
        self.ig_id = ig_id.into();
        self
    }

    pub fn graph_version(mut self, version: impl Into<String>) -> Self {
        self.graph_version = version.into();
        self
    }

    /// Point at a proxy or a test server instead of graph.facebook.com.
    pub fn graph_url(mut self, url: impl Into<String>) -> Self {
        self.graph_url = url.into().trim_end_matches('/').to_owned();
        self
    }

    pub fn timeout(mut self, timeout: Duration) -> Self {
        self.timeout = timeout;
        self
    }

    /// Share one connection pool across many clients. Build it with
    /// `redirect(Policy::none())`: a followed redirect can send a message twice.
    pub fn client(mut self, client: reqwest::Client) -> Self {
        self.client = client;
        self
    }

    /// Sign every call with `appsecret_proof`, which Meta requires when the app has
    /// "Require app secret" switched on.
    pub fn app_secret(mut self, app_secret: &str) -> Self {
        self.appsecret_proof =
            (!app_secret.is_empty()).then(|| hmac_hex(app_secret, self.access_token.as_bytes()));
        self
    }

    async fn call_graph(
        &self,
        method: Method,
        path: &str,
        params: Value,
        json: Option<Value>,
        timeout: Option<Duration>,
    ) -> Result<Value> {
        let mut params = query(params);
        if let Some(proof) = &self.appsecret_proof {
            params.push(("appsecret_proof".into(), proof.clone()));
        }
        let mut req = self
            .client
            .request(
                method.clone(),
                format!("{}/{}/{}", self.graph_url, self.graph_version, path),
            )
            .bearer_auth(&self.access_token)
            .query(&params)
            .timeout(timeout.unwrap_or(self.timeout));
        if let Some(json) = json {
            req = req.json(&json);
        }
        let response = req.send().await.map_err(|e| unreached(e, &method))?;
        parse(response, &method).await
    }

    /// Call any Graph API path. `params` is a JSON object for the query string (Null for none);
    /// `json` is the request body, if any.
    pub async fn request(
        &self,
        method: Method,
        path: &str,
        params: Value,
        json: Option<Value>,
    ) -> Result<Value> {
        self.call_graph(method, path, params, json, None).await
    }
}

impl Instagram {
    /// Every item of a list endpoint, following `paging.cursors.after`.
    pub fn paginate(&self, path: &str, params: Value) -> Pager<'_> {
        Pager {
            ig: self,
            path: path.to_owned(),
            params,
            items: Vec::new().into_iter(),
            done: false,
        }
    }
}

/// Items of a list endpoint, one at a time; see [`Instagram::paginate`].
pub struct Pager<'a> {
    ig: &'a Instagram,
    path: String,
    params: Value,
    items: std::vec::IntoIter<Value>,
    done: bool,
}

impl Pager<'_> {
    pub async fn next(&mut self) -> Result<Option<Value>> {
        loop {
            if let Some(item) = self.items.next() {
                return Ok(Some(item));
            }
            if self.done {
                return Ok(None);
            }
            let mut page = self
                .ig
                .request(Method::GET, &self.path, self.params.clone(), None)
                .await?;
            let after = page
                .pointer("/paging/cursors/after")
                .and_then(Value::as_str);
            match (after, page.pointer("/paging/next").and_then(Value::as_str)) {
                (Some(after), Some(_)) => {
                    if !self.params.is_object() {
                        self.params = json!({});
                    }
                    self.params["after"] = after.into();
                }
                _ => self.done = true,
            }
            if let Some(Value::Array(items)) = page.get_mut("data").map(Value::take) {
                self.items = items.into_iter();
            }
        }
    }
}

fn trusted_media_url(url: &str) -> Result<Url> {
    Url::parse(url)
        .ok()
        .filter(|u| {
            u.scheme() == "https"
                && u.username().is_empty()
                && u.password().is_none()
                && u.port().is_none()
                && u.host_str()
                    .is_some_and(|h| MEDIA_HOSTS.iter().any(|s| h.ends_with(s)))
        })
        .ok_or_else(|| fail("Untrusted media URL"))
}

impl Instagram {
    /// Stream a webhook attachment's URL in chunks. The token is only ever sent to Meta's own
    /// HTTPS media host, redirects are refused, and `max_bytes` stops oversized files.
    ///
    /// Unverified for Unified Login: Meta doesn't document how to download these URLs.
    pub async fn iter_media(&self, url: &str, max_bytes: Option<u64>) -> Result<MediaStream> {
        self.open_media(trusted_media_url(url)?, max_bytes).await
    }

    async fn open_media(&self, url: Url, max_bytes: Option<u64>) -> Result<MediaStream> {
        // A dedicated client: a shared one may follow redirects and carry the token along.
        let response = http_client()
            .get(url)
            .bearer_auth(&self.access_token)
            .timeout(Duration::from_secs(120))
            .send()
            .await
            .map_err(|e| unreached(e, &Method::GET))?;
        if response.status().is_redirection() {
            return Err(fail("Media redirects are not followed"));
        }
        if response.status().as_u16() >= 400 {
            let error = parse(response, &Method::GET).await.err();
            return Err(error.unwrap_or_else(|| fail("Media download failed")));
        }
        if let (Some(max), Some(length)) = (max_bytes, response.content_length()) {
            if length > max {
                return Err(fail("Media exceeds the size limit"));
            }
        }
        Ok(MediaStream {
            response,
            max_bytes,
            size: 0,
        })
    }

    /// Whole file in memory; use `iter_media` to stream large files to disk.
    pub async fn download_media(&self, url: &str, max_bytes: Option<u64>) -> Result<Vec<u8>> {
        self.iter_media(url, max_bytes).await?.read().await
    }
}

/// A media download in progress; see [`Instagram::iter_media`].
pub struct MediaStream {
    response: reqwest::Response,
    max_bytes: Option<u64>,
    size: u64,
}

impl MediaStream {
    pub async fn chunk(&mut self) -> Result<Option<Bytes>> {
        let chunk = self
            .response
            .chunk()
            .await
            .map_err(|e| unreached(e, &Method::GET))?;
        if let Some(chunk) = &chunk {
            self.size += chunk.len() as u64;
            if self.max_bytes.is_some_and(|max| self.size > max) {
                return Err(fail("Media exceeds the size limit"));
            }
        }
        Ok(chunk)
    }

    async fn read(mut self) -> Result<Vec<u8>> {
        let mut out = Vec::new();
        while let Some(chunk) = self.chunk().await? {
            out.extend_from_slice(&chunk);
        }
        Ok(out)
    }
}

// Behind fixed Meta hosts, so out of reach of the mocked server in tests/.
#[cfg(test)]
mod tests {
    use super::*;
    use wiremock::{Mock, MockServer, ResponseTemplate, matchers::any};

    async fn server(reply: ResponseTemplate) -> (MockServer, Url) {
        let server = MockServer::start().await;
        Mock::given(any()).respond_with(reply).mount(&server).await;
        let url = Url::parse(&server.uri()).unwrap();
        (server, url)
    }

    #[tokio::test]
    async fn exchanges_codes_without_leaking_the_secret() {
        let token = ResponseTemplate::new(200).set_body_json(json!({"access_token": "tok"}));
        let (server, url) = server(token).await;
        let params = json!({"client_id": "app1", "client_secret": "hush", "redirect_uri": null});
        assert_eq!(exchange(url.as_str(), params.clone()).await.unwrap(), "tok");
        let request = server.received_requests().await.unwrap().pop().unwrap();
        assert_eq!(request.method.as_str(), "GET");
        assert_eq!(
            request.url.query(),
            Some("client_id=app1&client_secret=hush")
        );
        assert!(request.headers.get("authorization").is_none());

        let error = exchange("http://127.0.0.1:9", params).await.unwrap_err();
        assert!(!error.message.contains("hush"), "{}", error.message);

        let (_empty, url) = self::server(ResponseTemplate::new(200).set_body_json(json!({}))).await;
        let error = exchange(url.as_str(), Value::Null).await.unwrap_err();
        assert!(error.message.contains("no access token"));
    }

    #[tokio::test]
    async fn downloads_media() {
        let ig = Instagram::new("tok");
        let (server, url) = server(ResponseTemplate::new(200).set_body_bytes("bytes")).await;
        let media = ig.open_media(url.clone(), Some(5)).await.unwrap();
        assert_eq!(media.read().await.unwrap(), b"bytes");
        let requests = server.received_requests().await.unwrap();
        assert_eq!(
            requests[0].headers.get("authorization").unwrap(),
            "Bearer tok"
        );

        let error = ig.open_media(url.clone(), Some(3)).await.err().unwrap();
        assert!(error.message.contains("size limit"));
        // No content-length to go by: stopped mid-stream.
        let mut unsized_media = ig.open_media(url, None).await.unwrap();
        unsized_media.max_bytes = Some(3);
        assert!(
            unsized_media
                .read()
                .await
                .unwrap_err()
                .message
                .contains("size limit")
        );
    }

    #[tokio::test]
    async fn refuses_media_redirects_and_reports_errors() {
        let ig = Instagram::new("tok");
        let (elsewhere, to) = server(ResponseTemplate::new(200)).await;
        let moved = ResponseTemplate::new(302).insert_header("location", to.as_str());
        let (_moved, url) = server(moved).await;
        assert!(
            ig.open_media(url, None)
                .await
                .err()
                .unwrap()
                .message
                .contains("redirect")
        );
        assert!(elsewhere.received_requests().await.unwrap().is_empty());

        let (_gone, url) = server(ResponseTemplate::new(404)).await;
        let error = ig.open_media(url, None).await.err().unwrap();
        assert_eq!((error.status, error.retryable), (404, false));
    }

    #[test]
    fn trusts_metas_media_host() {
        let url = "https://lookaside.fbsbx.com/ig_messaging_cdn/?asset_id=1&signature=s";
        assert_eq!(trusted_media_url(url).unwrap().as_str(), url);
    }
}
