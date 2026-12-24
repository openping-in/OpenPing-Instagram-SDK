# openping-instagram (Rust)

Async Rust client for Instagram messaging with Meta's Instagram API with Unified Login (Graph API,
default `v27.0`). Same endpoints and behaviour as the [Python package](../python/README.md), which
lists the requirements, error rules, and the calls that are still unverified. Not published yet.

```toml
[dependencies]
openping-instagram = { git = "https://github.com/openping-in/OpenPing-Instagram-SDK" }
```

```rust
use openping_instagram::{DEFAULT_GRAPH_VERSION, Instagram, SendOptions, exchange_code, verify_signature};

let token = exchange_code(code, "META_APP_ID", "META_APP_SECRET", None, DEFAULT_GRAPH_VERSION).await?;
let ig = Instagram::new(token).ig_id("IG_ID").app_secret("META_APP_SECRET");
ig.subscribe(&["messages", "messaging_postbacks"]).await?;

match ig.send_text("IGSID", "Hi", SendOptions::default()).await {
    Err(e) if e.retryable => { /* safe to send again */ }
    Err(e) if e.maybe_sent => { /* went out, outcome unknown: don't resend blindly */ }
    other => { other?; }
}

// Another account with the same client and connection pool:
ig.clone().ig_id("OTHER_ID").mark_seen("IGSID").await?;

verify_signature("META_APP_SECRET", &raw_body, signature_header);
```

Setters: `.ig_id()`, `.graph_version()`, `.graph_url()`, `.timeout()`, `.app_secret()` (signs calls
with `appsecret_proof`), `.client()` (shared `reqwest::Client`; build it with
`redirect(Policy::none())`, since a followed redirect can send a message twice).
Anything not wrapped: `ig.request(Method::GET, "<path>", params, body)`.

Test (from `rust/`): `cargo test`
