use atom_syndication::Feed;
use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use rss::Channel;
use std::collections::HashSet;
use std::time::Duration;
use tokio::task::JoinSet;

#[pyclass]
#[derive(Clone, Debug)]
struct NewsItem {
    #[pyo3(get)]
    title: String,
    #[pyo3(get)]
    link: String,
    #[pyo3(get)]
    summary: String,
    #[pyo3(get)]
    published: String,
    #[pyo3(get)]
    source: String,
}

#[pymethods]
impl NewsItem {
    fn __repr__(&self) -> String {
        format!("NewsItem(source='{}', title='{}')", self.source, self.title)
    }
}

fn strip_html(input: &str) -> String {
    let mut output = String::with_capacity(input.len());
    let mut inside_tag = false;

    for ch in input.chars() {
        match ch {
            '<' => inside_tag = true,
            '>' => inside_tag = false,
            _ if !inside_tag => output.push(ch),
            _ => {}
        }
    }

    output
        .replace("&nbsp;", " ")
        .replace("&amp;", "&")
        .replace("&quot;", "\"")
        .replace("&#39;", "'")
        .replace("&#039;", "'")
        .replace("&#8217;", "'")
        .replace("&#8220;", "\"")
        .replace("&#8221;", "\"")
        .replace("&mdash;", "—")
        .replace("&ndash;", "–")
        .split_whitespace()
        .collect::<Vec<&str>>()
        .join(" ")
}

fn parse_rss(bytes: &[u8], source_name: &str, limit: usize) -> Result<Vec<NewsItem>, rss::Error> {
    let channel = Channel::read_from(bytes)?;
    let items = channel
        .items()
        .iter()
        .take(limit)
        .map(|item| {
            let raw_desc = item.description().unwrap_or("");
            NewsItem {
                title: item.title().unwrap_or("Tanpa Judul").trim().to_string(),
                link: item.link().unwrap_or("").trim().to_string(),
                summary: strip_html(raw_desc),
                published: item.pub_date().unwrap_or("").trim().to_string(),
                source: source_name.to_string(),
            }
        })
        .collect();
    Ok(items)
}

fn parse_atom(
    bytes: &[u8],
    source_name: &str,
    limit: usize,
) -> Result<Vec<NewsItem>, atom_syndication::Error> {
    let feed = Feed::read_from(bytes)?;
    let items = feed
        .entries()
        .iter()
        .take(limit)
        .map(|entry| {
            let title_raw = entry.title().value.trim();
            let title = if title_raw.is_empty() {
                "Tanpa Judul".to_string()
            } else {
                title_raw.to_string()
            };

            let link = entry
                .links()
                .iter()
                .find(|l| l.rel() == "alternate")
                .or_else(|| entry.links().first())
                .map(|l| l.href().trim().to_string())
                .unwrap_or_default();

            let raw_summary = entry
                .summary()
                .map(|s| s.value.as_str())
                .or_else(|| entry.content().and_then(|c| c.value()))
                .unwrap_or("");

            let published = entry
                .published()
                .unwrap_or_else(|| entry.updated())
                .to_rfc3339();

            NewsItem {
                title,
                link,
                summary: strip_html(raw_summary),
                published,
                source: source_name.to_string(),
            }
        })
        .collect();
    Ok(items)
}

async fn fetch_single_feed(
    client: reqwest::Client,
    source_name: &str,
    url: &str,
    limit: usize,
) -> Result<Vec<NewsItem>, String> {
    let response = client
        .get(url)
        .send()
        .await
        .map_err(|e| format!("Gagal terhubung ke {} ({})", url, e))?;

    let status = response.status();
    if !status.is_success() {
        return Err(format!("HTTP error {} saat mengakses {}", status, url));
    }

    let bytes = response
        .bytes()
        .await
        .map_err(|e| format!("Gagal membaca isi respons dari {} ({})", url, e))?;

    let rss_err = match parse_rss(&bytes[..], source_name, limit) {
        Ok(items) => return Ok(items),
        Err(e) => e,
    };

    let atom_err = match parse_atom(&bytes[..], source_name, limit) {
        Ok(items) => return Ok(items),
        Err(e) => e,
    };

    Err(format!(
        "Format feed tidak dikenali ({} bytes). Error RSS: {} | Error Atom: {}",
        bytes.len(),
        rss_err,
        atom_err
    ))
}

#[pyfunction]
#[pyo3(signature = (limit_per_feed=3, feeds=None))]
fn fetch_ai_news(
    limit_per_feed: usize,
    feeds: Option<Vec<(String, String, Option<usize>)>>,
) -> PyResult<Vec<NewsItem>> {
    let raw_feeds = match feeds {
        Some(list) => list,
        None => {
            return Err(PyValueError::new_err(
                "Parameter 'feeds' wajib diisi dengan daftar (nama, url, limit_opsional) dari feeds.json.",
            ));
        }
    };

    let mut valid_feeds = Vec::new();
    for (source, url, feed_limit) in raw_feeds {
        let clean_url = url.trim().to_string();
        if clean_url.is_empty() {
            eprintln!("[Rust Info] Melewati feed '{}' karena URL kosong.", source);
            continue;
        }
        let clean_source = if source.trim().is_empty() {
            clean_url.clone()
        } else {
            source.trim().to_string()
        };
        let effective_limit = feed_limit.unwrap_or(limit_per_feed);
        if effective_limit == 0 {
            eprintln!(
                "[Rust Info] Melewati feed '{}' karena limit efektif bernilai 0.",
                clean_source
            );
            continue;
        }
        valid_feeds.push((clean_source, clean_url, effective_limit));
    }

    if valid_feeds.is_empty() {
        eprintln!("[Rust Info] Tidak ada daftar feed valid untuk diambil.");
        return Ok(Vec::new());
    }

    let rt = tokio::runtime::Runtime::new()
        .map_err(|e| PyRuntimeError::new_err(format!("Gagal membuat Tokio runtime: {}", e)))?;

    let items = rt.block_on(async {
        let client = reqwest::Client::builder()
            .user_agent("Mozilla/5.0 (compatible; RustNewsFetcher/0.1)")
            .timeout(Duration::from_secs(15))
            .build()
            .unwrap_or_else(|_| reqwest::Client::new());

        let mut set = JoinSet::new();

        for (source, url, effective_limit) in valid_feeds {
            let client_clone = client.clone();
            set.spawn(async move {
                let result = fetch_single_feed(client_clone, &source, &url, effective_limit).await;
                (source, result)
            });
        }

        let mut all_news = Vec::new();
        let mut seen_links = HashSet::new();

        while let Some(res) = set.join_next().await {
            match res {
                Ok((source, Ok(feed_items))) => {
                    if feed_items.is_empty() {
                        eprintln!("[Rust Info] Feed {} berhasil dibaca tetapi 0 item.", source);
                    }
                    for item in feed_items {
                        if !item.link.is_empty() && seen_links.insert(item.link.clone()) {
                            all_news.push(item);
                        }
                    }
                }
                Ok((source, Err(reason))) => {
                    eprintln!("[Rust Error] {}: {}", source, reason);
                }
                Err(join_err) => {
                    eprintln!("[Rust Error] Task async gagal dijalankan: {}", join_err);
                }
            }
        }

        all_news
    });

    Ok(items)
}

#[pymodule]
fn rust_fetcher(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<NewsItem>()?;
    m.add_function(wrap_pyfunction!(fetch_ai_news, m)?)?;
    Ok(())
}