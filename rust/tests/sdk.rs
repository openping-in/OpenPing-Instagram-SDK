use std::time::Duration;

use hmac::{Hmac, Mac};
use openping_instagram::{Error, Instagram, SendOptions, verify_challenge, verify_signature};
use reqwest::Method;
use serde_json::{Value, json};
use sha2::Sha256;
use wiremock::matchers::any;
use wiremock::{Mock, MockServer, Request, ResponseTemplate};

async fn server(status: u16, body: Value) -> MockServer {
    let server = MockServer::start().await;
    let reply = ResponseTemplate::new(status).set_body_json(body);
    Mock::given(any()).respond_with(reply).mount(&server).await;
    server
}

fn client(server: &MockServer) -> Instagram {
    Instagram::new("tok").ig_id("ig1").graph_url(server.uri())
}

async fn last(server: &MockServer) -> Request {
    server.received_requests().await.unwrap().pop().unwrap()
}

fn body(req: &Request) -> Value {
    serde_json::from_slice(&req.body).unwrap()
}

fn params(req: &Request) -> Value {
    req.url
        .query_pairs()
        .map(|(k, v)| (k.into_owned(), Value::from(v.into_owned())))
        .collect::<serde_json::Map<_, _>>()
        .into()
}

const SAFE: (bool, bool) = (true, false);
const UNSURE: (bool, bool) = (false, true);
const FINAL: (bool, bool) = (false, false);

fn flags(error: &Error) -> (bool, bool) {
    (error.retryable, error.maybe_sent)
}

async fn error_with(status: u16, error: Value, method: Method) -> Error {
    let s = server(status, json!({"error": error})).await;
    client(&s)
        .request(method, "ig1/messages", Value::Null, None)
        .await
        .unwrap_err()
}

#[tokio::test]
async fn classifies_errors() {
    // Throttled: Meta refused it, so a message can be sent again.
    for code in [4, 17, 341, 613, 80002, 80006] {
        assert_eq!(
            flags(&error_with(400, json!({"code": code}), Method::POST).await),
            SAFE,
            "{code}"
        );
    }
    assert_eq!(flags(&error_with(429, json!({}), Method::POST).await), SAFE);

    // Unknown outcome: only reads may be repeated.
    for (status, error) in [
        (500, json!({})),
        (502, json!({})),
        (503, json!({})),
        (504, json!({})),
        (500, json!({"code": 2, "is_transient": true})),
        (400, json!({"code": 1, "error_subcode": 1357046})),
    ] {
        assert_eq!(
            flags(&error_with(status, error.clone(), Method::POST).await),
            UNSURE,
            "{status} {error}"
        );
        assert_eq!(
            flags(&error_with(status, error.clone(), Method::GET).await),
            SAFE,
            "{status} {error}"
        );
    }

    // Refused for good: outside the window, blocked user, bad token, messaging access off.
    for (code, subcode) in [
        (10, 2534022),
        (551, 1545041),
        (190, 0),
        (200, 2534041),
        (368, 0),
    ] {
        let error = json!({"code": code, "error_subcode": subcode});
        assert_eq!(
            flags(&error_with(400, error, Method::POST).await),
            FINAL,
            "{code}"
        );
    }
    let transient = json!({"code": 100, "is_transient": true});
    assert_eq!(flags(&error_with(400, transient, Method::POST).await), SAFE);

    let error = json!({"code": 10, "error_subcode": 2534022, "message": "raw", "error_user_msg": "Outside the window"});
    let error = error_with(400, error, Method::POST).await;
    assert_eq!(error.status, 400);
    assert_eq!(
        error.detail(),
        json!({"message": "Outside the window", "title": null, "code": 10, "subcode": 2534022,
               "retryable": false, "maybe_sent": false})
    );
    assert_eq!(
        error_with(400, json!("not an object"), Method::GET)
            .await
            .message,
        "Instagram API request failed"
    );
}

#[tokio::test]
async fn sends_requests() {
    let s = server(200, json!({"success": true})).await;
    let raw = client(&s)
        .request(
            Method::POST,
            "x/y",
            json!({"a": 1, "b": null, "c": ["d"]}),
            Some(json!({"b": 2})),
        )
        .await;
    assert_eq!(raw.unwrap(), json!({"success": true}));
    let req = last(&s).await;
    assert_eq!(
        (req.method.as_str(), req.url.path()),
        ("POST", "/v27.0/x/y")
    );
    assert_eq!(params(&req), json!({"a": "1", "c": r#"["d"]"#}));
    assert_eq!(req.headers.get("authorization").unwrap(), "Bearer tok");
    assert_eq!(body(&req), json!({"b": 2}));

    client(&s)
        .graph_version("v99.0")
        .request(Method::GET, "x", Value::Null, None)
        .await
        .unwrap();
    assert_eq!(last(&s).await.url.path(), "/v99.0/x");

    let s = server(200, json!(["proxy"])).await;
    assert_eq!(
        client(&s)
            .request(Method::GET, "x", Value::Null, None)
            .await
            .unwrap(),
        json!({})
    );
    let error = error_with(200, json!({"code": 100}), Method::GET).await;
    assert_eq!((error.status, error.code), (200, Some(100)));
}

#[tokio::test]
async fn redirects_are_errors_and_not_followed() {
    let elsewhere = server(200, json!({"message_id": "m1"})).await;
    let s = MockServer::start().await;
    let reply = ResponseTemplate::new(307).insert_header("location", elsewhere.uri().as_str());
    Mock::given(any()).respond_with(reply).mount(&s).await;
    let error = client(&s)
        .request(Method::POST, "ig1/messages", Value::Null, Some(json!({})))
        .await
        .unwrap_err();
    assert_eq!(error.status, 307);
    assert!(elsewhere.received_requests().await.unwrap().is_empty());
}

#[tokio::test]
async fn classifies_lost_requests() {
    // Nothing listens on port 9 here: the connection is refused, so nothing was sent.
    let refused = Instagram::new("tok").graph_url("http://127.0.0.1:9");
    let error = refused
        .request(Method::POST, "ig1/messages", Value::Null, None)
        .await
        .unwrap_err();
    assert_eq!(flags(&error), SAFE);

    let s = MockServer::start().await;
    let reply = ResponseTemplate::new(200).set_delay(Duration::from_secs(2));
    Mock::given(any()).respond_with(reply).mount(&s).await;
    let slow = client(&s).timeout(Duration::from_millis(200));
    let error = slow
        .request(Method::POST, "ig1/messages", json!({"x": "hush"}), None)
        .await
        .unwrap_err();
    assert_eq!(flags(&error), UNSURE);
    assert!(!error.message.contains("hush"));
    assert_eq!(
        flags(
            &slow
                .request(Method::GET, "x", Value::Null, None)
                .await
                .unwrap_err()
        ),
        SAFE
    );
}

fn sign(key: &str, body: &[u8]) -> String {
    let mut mac = Hmac::<Sha256>::new_from_slice(key.as_bytes()).unwrap();
    mac.update(body);
    mac.finalize()
        .into_bytes()
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect()
}

#[tokio::test]
async fn signs_calls_with_appsecret_proof() {
    let s = server(200, json!({})).await;
    client(&s)
        .app_secret("s3")
        .request(Method::GET, "x", json!({"a": 1}), None)
        .await
        .unwrap();
    assert_eq!(
        params(&last(&s).await),
        json!({"a": "1", "appsecret_proof": sign("s3", b"tok")})
    );
    client(&s)
        .request(Method::GET, "x", Value::Null, None)
        .await
        .unwrap();
    assert_eq!(params(&last(&s).await), json!({}));
}

#[tokio::test]
async fn paginates_until_there_is_no_next_page() {
    let s = MockServer::start().await;
    let page = |req: &Request| {
        ResponseTemplate::new(200).set_body_json(if params(req)["after"] == "c1" {
            json!({"data": [{"id": 3}], "paging": {"cursors": {"after": "c2"}}})
        } else {
            json!({"data": [{"id": 1}, {"id": 2}], "paging": {"cursors": {"after": "c1"}, "next": "https://n"}})
        })
    };
    Mock::given(any()).respond_with(page).mount(&s).await;
    for start in [json!({"fields": "id"}), Value::Null] {
        let ig = client(&s);
        let mut pager = ig.paginate("x", start);
        let mut ids = Vec::new();
        while let Some(item) = pager.next().await.unwrap() {
            ids.push(item["id"].as_i64().unwrap());
        }
        assert_eq!(ids, [1, 2, 3]);
        assert_eq!(params(&last(&s).await)["after"], "c1");
    }
    assert_eq!(s.received_requests().await.unwrap().len(), 4);
}

#[tokio::test]
async fn never_sends_the_token_to_untrusted_media_hosts() {
    for url in [
        "https://evil.example/f",
        "http://lookaside.fbsbx.com/f",
        "https://evilfbsbx.com/f",
        "https://lookaside.fbsbx.com.evil.example/f",
        "https://lookaside.fbsbx.com:8443/f",
        "https://user:pw@lookaside.fbsbx.com/f",
        "https://evil.example/?x=.fbsbx.com",
        "https://evil.example#.fbsbx.com",
        r"https://evil.example\.fbsbx.com/f",
        "https://lookaside.fbsbx.com:bad/f",
        "https://[bad",
        "not a url",
        "",
    ] {
        let error = Instagram::new("tok")
            .download_media(url, None)
            .await
            .expect_err(url);
        assert!(
            error.message.contains("Untrusted"),
            "{url}: {}",
            error.message
        );
    }
}

#[test]
fn verifies_webhook_signatures() {
    let good = format!("sha256={}", sign("secret", b"{}"));
    let other = format!("sha256={}", sign("other", b"{}"));
    assert!(verify_signature("secret", b"{}", Some(&good)));
    assert!(!verify_signature("secret", b"{ }", Some(&good)));
    assert!(!verify_signature(
        "",
        b"{}",
        Some(&format!("sha256={}", sign("", b"{}")))
    ));
    for header in [
        None,
        Some(""),
        Some("sha256=bad"),
        Some("sha256=\u{e9}"),
        Some(other.as_str()),
    ] {
        assert!(!verify_signature("secret", b"{}", header));
    }
}

#[test]
fn verifies_webhook_challenges() {
    let check =
        |mode, token, expected| verify_challenge(Some(mode), Some(token), Some("42"), expected);
    assert_eq!(check("subscribe", "v", "v").as_deref(), Some("42"));
    assert_eq!(check("subscribe", "v", "x"), None);
    assert_eq!(check("other", "v", "v"), None);
    assert_eq!(check("subscribe", "", ""), None);
}

#[tokio::test]
async fn lists_accounts() {
    let s = server(200, json!({"data": []})).await;
    client(&s).list_accounts(None, None, None).await.unwrap();
    let req = last(&s).await;
    assert_eq!(
        (req.method.as_str(), req.url.path()),
        ("GET", "/v27.0/me/assigned_instagram_accounts")
    );
    assert_eq!(params(&req), json!({"fields": "id,username"}));
    client(&s)
        .list_accounts(None, Some(5), Some("c1"))
        .await
        .unwrap();
    assert_eq!(
        params(&last(&s).await),
        json!({"fields": "id,username", "limit": "5", "after": "c1"})
    );
}

#[tokio::test]
async fn manages_subscriptions() {
    let s = server(200, json!({"success": true})).await;
    client(&s)
        .subscribe(&["messages", "messaging_seen"])
        .await
        .unwrap();
    let req = last(&s).await;
    assert_eq!(
        (req.method.as_str(), req.url.path()),
        ("POST", "/v27.0/ig1/subscribed_apps")
    );
    assert_eq!(
        params(&req),
        json!({"subscribed_fields": "messages,messaging_seen"})
    );
    client(&s).ig_id("ig2").unsubscribe().await.unwrap();
    let req = last(&s).await;
    assert_eq!(
        (req.method.as_str(), req.url.path()),
        ("DELETE", "/v27.0/ig2/subscribed_apps")
    );
}

#[tokio::test]
async fn gets_user_profiles() {
    let s = server(200, json!({"name": "Peter"})).await;
    client(&s).get_user_profile("u1", None).await.unwrap();
    let req = last(&s).await;
    assert_eq!((req.method.as_str(), req.url.path()), ("GET", "/v27.0/u1"));
    let fields = "name,username,profile_pic,is_verified_user,follower_count,is_user_follow_business,is_business_follow_user";
    assert_eq!(params(&req), json!({"fields": fields}));
    client(&s)
        .get_user_profile("u1", Some("name"))
        .await
        .unwrap();
    assert_eq!(params(&last(&s).await), json!({"fields": "name"}));
}

fn reply_to(mid: &str) -> SendOptions {
    SendOptions {
        reply_to: Some(mid.into()),
        ..Default::default()
    }
}

#[tokio::test]
async fn sends_messages() {
    let s = server(200, json!({"recipient_id": "u1", "message_id": "m1"})).await;
    let heart = json!({"attachment": {"type": "like_heart"}});
    let sent = client(&s)
        .send("u1", heart.clone(), SendOptions::default())
        .await
        .unwrap();
    assert_eq!(sent["message_id"], "m1");
    let req = last(&s).await;
    assert_eq!(
        (req.method.as_str(), req.url.path()),
        ("POST", "/v27.0/ig1/messages")
    );
    assert_eq!(req.headers.get("authorization").unwrap(), "Bearer tok");
    assert_eq!(
        body(&req),
        json!({"recipient": {"id": "u1"}, "message": heart})
    );

    client(&s)
        .ig_id("ig2")
        .send("u1", heart.clone(), reply_to("m0"))
        .await
        .unwrap();
    let req = last(&s).await;
    assert_eq!(req.url.path(), "/v27.0/ig2/messages");
    assert_eq!(
        body(&req),
        json!({"recipient": {"id": "u1"}, "message": heart, "reply_to": {"mid": "m0"}})
    );
}

#[tokio::test]
async fn honours_the_send_timeout() {
    let s = MockServer::start().await;
    let reply = ResponseTemplate::new(200).set_delay(Duration::from_secs(2));
    Mock::given(any()).respond_with(reply).mount(&s).await;
    let options = SendOptions {
        timeout: Some(Duration::from_millis(100)),
        ..Default::default()
    };
    let error = client(&s)
        .send("u1", json!({"text": "hi"}), options)
        .await
        .unwrap_err();
    assert_eq!(flags(&error), UNSURE);
}

#[tokio::test]
async fn sends_text() {
    let s = server(200, json!({})).await;
    client(&s)
        .send_text("u1", "h\u{e9} \u{1f44b}", reply_to("m0"))
        .await
        .unwrap();
    assert_eq!(
        body(&last(&s).await),
        json!({"recipient": {"id": "u1"}, "message": {"text": "h\u{e9} \u{1f44b}"}, "reply_to": {"mid": "m0"}})
    );
}

#[tokio::test]
async fn sends_media() {
    // Slower than the client's timeout: media gets a longer one.
    let s = MockServer::start().await;
    let reply = ResponseTemplate::new(200)
        .set_body_json(json!({}))
        .set_delay(Duration::from_millis(300));
    Mock::given(any()).respond_with(reply).mount(&s).await;
    let ig = client(&s).timeout(Duration::from_millis(50));
    ig.send_media("u1", "video", "https://x/y.mp4", SendOptions::default())
        .await
        .unwrap();
    let attachment = json!({"type": "video", "payload": {"url": "https://x/y.mp4"}});
    assert_eq!(
        body(&last(&s).await),
        json!({"recipient": {"id": "u1"}, "message": {"attachment": attachment}})
    );
}

#[tokio::test]
async fn marks_messages_seen() {
    let s = server(200, json!({"recipient_id": "u1"})).await;
    client(&s).mark_seen("u1").await.unwrap();
    let req = last(&s).await;
    assert_eq!(
        (req.method.as_str(), req.url.path()),
        ("POST", "/v27.0/ig1/messages")
    );
    assert_eq!(
        body(&req),
        json!({"recipient": {"id": "u1"}, "sender_action": "mark_seen"})
    );
}

#[tokio::test]
async fn sets_the_typing_indicator() {
    let s = server(200, json!({"recipient_id": "u1"})).await;
    client(&s).set_typing("u1", true).await.unwrap();
    assert_eq!(
        body(&last(&s).await),
        json!({"recipient": {"id": "u1"}, "sender_action": "typing_on"})
    );
    client(&s).set_typing("u1", false).await.unwrap();
    assert_eq!(body(&last(&s).await)["sender_action"], "typing_off");
}
