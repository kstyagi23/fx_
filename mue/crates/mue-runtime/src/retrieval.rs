//! Explicit, one-file retrieval for a host-supplied question. No persistent
//! index, model calls or implicit reads of paths found inside the document.
use crate::{CancellationToken, ToolContext, file_tools};
use mue_core::{Error, Result};
use serde::Serialize;
use std::{cmp::Reverse, collections::BTreeMap, path::Path};

const MAX_LINES: usize = 100_000;
const MAX_TERMS: usize = 64;
const MAX_EXCERPTS: usize = 8;
const MAX_BYTES: usize = 4096;

#[derive(Debug, Serialize)]
pub struct Excerpt {
    pub line: usize,
    pub text: String,
    pub clipped: bool,
}

#[derive(Debug, Serialize)]
pub struct Retrieval {
    pub path: String,
    pub sha256: String,
    pub results: Vec<Excerpt>,
}

/// Fetch exact, line-numbered excerpts from one relative path inside the
/// workspace, even when the caller allows wider access for other tools.
pub async fn retrieve(context: &ToolContext, path: &str, query: &str) -> Result<Retrieval> {
    if path.is_empty()
        || path.len() > 512
        || path.chars().any(char::is_control)
        || Path::new(path).components().any(|part| {
            !matches!(
                part,
                std::path::Component::Normal(_) | std::path::Component::CurDir
            )
        })
    {
        return Err(Error::new(
            "retrieve_path",
            "use one relative workspace file",
        ));
    }
    if query.trim().is_empty() || query.len() > 4096 {
        return Err(Error::new(
            "retrieve_query",
            "supply a question of 1 to 4096 UTF-8 bytes",
        ));
    }
    let mut local = context.clone();
    local.allow_system_paths = false;
    local.cancel = context.cancel.child_token();
    let cancel = local.cancel.clone();
    let path = path.to_owned();
    let query = query.to_owned();
    let job = tokio::task::spawn_blocking(move || {
        if local.cancel.is_cancelled() {
            return Err(Error::new("cancelled", "retrieval cancelled"));
        }
        let resolved = local.resolve(&path, false)?;
        if !resolved.is_file() {
            return Err(Error::new("retrieve_path", "expected a regular file"));
        }
        let bytes = file_tools::read_bounded(&resolved)?;
        let data = std::str::from_utf8(&bytes)
            .ok()
            .filter(|s| !s.contains('\0'))
            .ok_or_else(|| Error::new("retrieve_text", "expected UTF-8 text without NUL bytes"))?;
        let mut selection = Retrieval {
            path,
            sha256: crate::git::digest(&bytes),
            results: Vec::new(),
        };
        selection.select(
            data,
            &query,
            local.max_output_bytes.min(MAX_BYTES),
            &local.cancel,
        )?;
        Ok(selection)
    });
    tokio::select! {
        biased;
        _ = context.cancel.cancelled() => Err(Error::new("cancelled", "retrieval cancelled")),
        result = tokio::time::timeout(context.timeout, job) => match result {
            Ok(result) => result.map_err(|_| Error::new("file_worker", "retrieval worker stopped"))?,
            Err(_) => {
                cancel.cancel();
                Err(Error::new("tool_timeout", "retrieval deadline exceeded"))
            }
        }
    }
}

// Exact, case-insensitive alphanumeric terms. Retain byte offsets into the
// original text for a UTF-8 safe preview even if lowercasing changes length.
fn words(text: &str) -> impl Iterator<Item = (usize, &str)> {
    let mut offset = 0;
    text.split(|c: char| !c.is_alphanumeric())
        .filter_map(move |word| {
            let start = offset;
            offset += word.len();
            if offset < text.len() {
                offset += text[offset..].chars().next().unwrap().len_utf8();
            }
            (2..=64).contains(&word.len()).then_some((start, word))
        })
}

fn vocabulary<'a>(words: impl Iterator<Item = &'a str>) -> BTreeMap<String, usize> {
    let mut indexes = BTreeMap::new();
    for word in words {
        let index = indexes.len();
        indexes.entry(word.to_lowercase()).or_insert(index);
        if indexes.len() == MAX_TERMS {
            break;
        }
    }
    indexes
}

// In a mostly tabular file the only prose line can make "the" and "and"
// look like unusually good evidence. Keep explicit uppercase codes (e.g.
// OR) and single-term lookups, even when they spell a common word.
fn query_terms(question: &str) -> BTreeMap<String, usize> {
    const COMMON: &[&str] = &[
        "an", "and", "are", "as", "at", "be", "by", "for", "from", "in", "is", "it", "of", "on",
        "or", "that", "the", "this", "to", "was", "what", "when", "where", "which", "with",
    ];
    let single = words(question).nth(1).is_none();
    vocabulary(words(question).map(|(_, term)| term).filter(|term| {
        single
            || term.bytes().all(|b| b.is_ascii_uppercase())
            || !COMMON.contains(&term.to_ascii_lowercase().as_str())
    }))
}

fn rank(
    data: &str,
    terms: &BTreeMap<String, usize>,
    previous: &[Excerpt],
    cancel: &CancellationToken,
) -> Result<Vec<Excerpt>> {
    let mut frequency = [0usize; MAX_TERMS];
    let mut matches = Vec::new();
    let mut count = 0;
    for (index, line) in data.lines().enumerate() {
        if cancel.is_cancelled() {
            return Err(Error::new("cancelled", "retrieval cancelled"));
        }
        if index >= MAX_LINES {
            return Err(Error::new("retrieve_limit", "file exceeds 100000 lines"));
        }
        count += 1;
        let mut mask = 0u64;
        for (_, word) in words(line) {
            if let Some(&n) = terms.get(&word.to_lowercase()) {
                let bit = 1u64 << n;
                if mask & bit == 0 {
                    frequency[n] += 1;
                    mask |= bit;
                }
            }
        }
        if mask != 0 && !previous.iter().any(|s| s.line == index + 1) {
            matches.push((index + 1, line, mask));
        }
    }
    // Integer inverse document frequency, counting each term once per line.
    // Ignore ubiquitous words on large inputs and common IDs during expansion.
    let weights = frequency.map(|n| {
        if n == 0 || (count >= 16 && n * 4 > count) || (!previous.is_empty() && n > 8) {
            0
        } else {
            1 + (count / n).ilog2()
        }
    });
    let mut top = Vec::new();
    for (line, text, mut mask) in matches {
        let mut score = 0;
        while mask != 0 {
            score += weights[mask.trailing_zeros() as usize];
            mask &= mask - 1;
        }
        if score == 0 {
            continue;
        }
        let item = (Reverse(score), line, text);
        let pos = top.partition_point(|v| v < &item);
        if pos < MAX_EXCERPTS {
            top.insert(pos, item);
            top.truncate(MAX_EXCERPTS);
        }
    }
    let Some(&(Reverse(best), _, _)) = top.first() else {
        return Ok(Vec::new());
    };
    let mut selected = Vec::new();
    for (Reverse(score), line, text) in top {
        if score * 2 < best {
            break;
        }
        let mut target = 0..0;
        let mut weight = 0;
        for (start, word) in words(text) {
            if let Some(&i) = terms.get(&word.to_lowercase())
                && weights[i] > weight
            {
                weight = weights[i];
                target = start..start + word.len();
            }
        }
        let excerpt = file_tools::preview(text, target, 512);
        selected.push(Excerpt {
            line,
            text: excerpt.into(),
            clipped: excerpt.len() != text.len(),
        });
    }
    Ok(selected)
}

impl Retrieval {
    fn select(
        &mut self,
        data: &str,
        question: &str,
        budget: usize,
        cancel: &CancellationToken,
    ) -> Result<()> {
        let query = query_terms(question);
        let primary = rank(data, &query, &[], cancel)?;
        if primary.is_empty() {
            return Err(Error::new(
                "retrieve_no_match",
                "no distinctive terms matched; provide a name, identifier or phrase from the file",
            ));
        }
        self.include(primary, budget);
        if self.results.is_empty() {
            return Err(Error::new(
                "retrieve_limit",
                "no excerpt fits the byte budget",
            ));
        }
        // One hop via numeric or mixed identifiers seen in the visible
        // excerpts. Repeated IDs can link two records far apart in a file.
        if self.results.len() < MAX_EXCERPTS {
            let ids = vocabulary(
                self.results
                    .iter()
                    .flat_map(|s| words(&s.text))
                    .map(|(_, word)| word)
                    .filter(|w| {
                        w.len() >= 4
                            && w.bytes().any(|b| b.is_ascii_digit())
                            && !query.contains_key(&w.to_lowercase())
                    }),
            );
            if !ids.is_empty() {
                let linked = rank(data, &ids, &self.results, cancel)?;
                self.include(linked, budget);
            }
        }
        self.results.sort_by_key(|s| s.line);
        Ok(())
    }

    fn include(&mut self, excerpts: Vec<Excerpt>, budget: usize) {
        for entry in excerpts {
            if self.results.len() >= MAX_EXCERPTS {
                break;
            }
            self.results.push(entry);
            if serde_json::to_vec(self).map_or(true, |v| v.len() > budget) {
                self.results.pop();
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn queries_follow_one_id_and_keep_source_order_without_reading_other_files() {
        let dir = tempfile::tempdir().unwrap();
        let context = ToolContext::new(dir.path(), CancellationToken::new()).unwrap();
        let source = format!(
            "phase job=TT865 state=waiting\r\n{}phase cobalt status: job=TT865\r\nphase amber status: job=CA284\r\n",
            "phase job=ignored state=ready\r\n".repeat(8000)
        );
        std::fs::write(dir.path().join("jobs.log"), &source).unwrap();
        std::fs::write(dir.path().join("unrelated"), "cobalt job=AX565").unwrap();
        let r = retrieve(&context, "jobs.log", "What is the state of COBALT?")
            .await
            .unwrap();
        assert_eq!(r.path, "jobs.log");
        assert_eq!(r.sha256, crate::git::digest(source.as_bytes()));
        assert_eq!(r.results.len(), 2);
        assert_eq!(r.results[0].line, 1);
        assert_eq!(r.results[0].text, "phase job=TT865 state=waiting");
        assert_eq!(r.results[1].line, 8002);
        assert!(!r.results[1].clipped);
        assert_eq!(
            retrieve(&context, "jobs.log", "state of unrelated?")
                .await
                .unwrap_err()
                .code,
            "retrieve_no_match"
        );
    }

    #[tokio::test]
    async fn stray_articles_and_conjunctions_do_not_select_unrelated_records() {
        let dir = tempfile::tempdir().unwrap();
        let context = ToolContext::new(dir.path(), CancellationToken::new()).unwrap();
        let source = format!(
            "the pump is running and linked to UNIT441\nUNIT441 private note\n{}OR: loading\nA27: shipped\n",
            "unassigned\n".repeat(100)
        );
        std::fs::write(dir.path().join("states"), source).unwrap();
        for (question, expected) in [
            ("What is the state of A27?", "A27: shipped"),
            ("Which is the OR record?", "OR: loading"),
            ("or", "OR: loading"),
        ] {
            let r = retrieve(&context, "states", question).await.unwrap();
            assert_eq!(r.results.len(), 1);
            assert_eq!(r.results[0].text, expected);
        }
        assert_eq!(
            retrieve(&context, "states", "Where are the beacons and lamps?")
                .await
                .unwrap_err()
                .code,
            "retrieve_no_match"
        );
    }

    #[tokio::test]
    async fn term_offsets_are_utf8_safe_and_excerpt_bytes_include_json_escaping() {
        let dir = tempfile::tempdir().unwrap();
        let mut context = ToolContext::new(dir.path(), CancellationToken::new()).unwrap();
        let text = "…—İSTANBUL:  → key=αβ2!";
        for (i, word) in words(text) {
            assert_eq!(&text[i..i + word.len()], word);
        }
        context.max_output_bytes = 1024;
        let line = format!(
            "{}{} ÉTOILE: {:?}\n",
            "界".repeat(500),
            "\\".repeat(40),
            "åß"
        );
        std::fs::write(dir.path().join("rows"), line.repeat(12)).unwrap();
        let r = retrieve(&context, "rows", "étoile").await.unwrap();
        assert_eq!(r.results.len(), 1);
        assert!(r.results[0].clipped && r.results[0].text.contains("ÉTOILE"));
        assert!(serde_json::to_vec(&r).unwrap().len() <= 1024);
        context.max_output_bytes = 16;
        assert_eq!(
            retrieve(&context, "rows", "étoile").await.unwrap_err().code,
            "retrieve_limit"
        );
    }

    #[tokio::test]
    async fn retrieval_limits_apply_even_with_explicit_system_paths() {
        let root = tempfile::tempdir().unwrap();
        let work = root.path().join("work");
        std::fs::create_dir(&work).unwrap();
        std::fs::write(root.path().join("outside"), "another source").unwrap();
        let mut context = ToolContext::new(&work, CancellationToken::new()).unwrap();
        context.allow_system_paths = true;
        for path in ["../outside", ".", root.path().to_str().unwrap()] {
            assert_eq!(
                retrieve(&context, path, "source").await.unwrap_err().code,
                "retrieve_path"
            );
        }
        #[cfg(unix)]
        {
            std::os::unix::fs::symlink(root.path().join("outside"), work.join("link")).unwrap();
            assert_eq!(
                retrieve(&context, "link", "source").await.unwrap_err().code,
                "path_denied"
            );
        }
        for (contents, error) in [
            (vec![0xff], "retrieve_text"),
            (b"source\0".to_vec(), "retrieve_text"),
            (vec![b'\n'; MAX_LINES + 1], "retrieve_limit"),
            (vec![b'x'; 4 * 1024 * 1024 + 1], "file_limit"),
        ] {
            std::fs::write(work.join("data"), contents).unwrap();
            assert_eq!(
                retrieve(&context, "data", "source").await.unwrap_err().code,
                error
            );
        }
        for query in [" ", &"a".repeat(4097)] {
            assert_eq!(
                retrieve(&context, "data", query).await.unwrap_err().code,
                "retrieve_query"
            );
        }
        std::fs::write(work.join("data"), "alpha beta").unwrap();
        context.cancel.cancel();
        assert_eq!(
            retrieve(&context, "data", "alpha").await.unwrap_err().code,
            "cancelled"
        );
    }
}
