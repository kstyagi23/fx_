use mue_core::{Error, Result};

/// Decode bytes only after a complete line (a UTF-8 codepoint can span chunks).
pub(crate) struct FrameDecoder {
    line: Vec<u8>,
    sse_data: Option<Vec<u8>>,
    limit: usize,
}

impl FrameDecoder {
    pub fn sse(limit: usize) -> Self {
        Self {
            line: Vec::new(),
            sse_data: Some(Vec::new()),
            limit,
        }
    }

    pub fn ndjson(limit: usize) -> Self {
        Self {
            line: Vec::new(),
            sse_data: None,
            limit,
        }
    }

    pub fn feed(&mut self, bytes: &[u8]) -> Result<Vec<String>> {
        let mut events = Vec::new();
        for &byte in bytes {
            if byte == b'\n' {
                self.finish_line(&mut events)?;
            } else {
                if self.line.len() + self.sse_data.as_ref().map_or(0, Vec::len) >= self.limit {
                    return Err(Error::new(
                        "stream_limit",
                        "model frame exceeds its byte limit",
                    ));
                }
                self.line.push(byte);
            }
        }
        Ok(events)
    }

    pub fn finish(&mut self) -> Result<Vec<String>> {
        let mut events = Vec::new();
        if !self.line.is_empty() {
            self.finish_line(&mut events)?;
        }
        self.dispatch(&mut events)?;
        Ok(events)
    }

    fn finish_line(&mut self, events: &mut Vec<String>) -> Result<()> {
        if self.line.last() == Some(&b'\r') {
            self.line.pop();
        }
        if self.sse_data.is_none() {
            if !self.line.is_empty() {
                events.push(
                    String::from_utf8(std::mem::take(&mut self.line)).map_err(|_| {
                        Error::new("invalid_stream", "NDJSON frame is not valid UTF-8")
                    })?,
                );
            }
        } else if self.line.is_empty() {
            self.dispatch(events)?;
        } else if let Some(data) = &mut self.sse_data
            && self.line.starts_with(b"data:")
        {
            let start = if self.line.get(5) == Some(&b' ') {
                6
            } else {
                5
            };
            data.extend_from_slice(&self.line[start..]);
            data.push(b'\n');
        }
        self.line.clear();
        Ok(())
    }

    fn dispatch(&mut self, events: &mut Vec<String>) -> Result<()> {
        let Some(data) = self.sse_data.as_mut().filter(|data| !data.is_empty()) else {
            return Ok(());
        };
        data.pop();
        let data = std::mem::take(data);
        events.push(
            String::from_utf8(data)
                .map_err(|_| Error::new("invalid_stream", "SSE data is not valid UTF-8"))?,
        );
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_chunk_boundary_preserves_utf8_and_multiline_frames() {
        let input =
            ":keepalive\r\ndata: {\"text\":\"héllo\"}\r\n\r\ndata: a\ndata: b\n\n".as_bytes();
        for split in 0..=input.len() {
            let mut decoder = FrameDecoder::sse(1024);
            let mut events = decoder.feed(&input[..split]).unwrap();
            events.extend(decoder.feed(&input[split..]).unwrap());
            events.extend(decoder.finish().unwrap());
            assert_eq!(events, vec!["{\"text\":\"héllo\"}", "a\nb"]);
        }
    }

    #[test]
    fn oversized_unterminated_frames_are_rejected() {
        let mut decoder = FrameDecoder::sse(16);
        assert_eq!(
            decoder
                .feed(b"data: 01234567890123456789")
                .unwrap_err()
                .code,
            "stream_limit"
        );
    }

    #[test]
    fn ndjson_handles_crlf_split_characters_and_final_line_without_newline() {
        let input = "{\"a\":\"λ\"}\r\n\n{\"done\":true}".as_bytes();
        for split in 0..=input.len() {
            let mut decoder = FrameDecoder::ndjson(64);
            let mut frames = decoder.feed(&input[..split]).unwrap();
            frames.extend(decoder.feed(&input[split..]).unwrap());
            frames.extend(decoder.finish().unwrap());
            assert_eq!(frames, ["{\"a\":\"λ\"}", "{\"done\":true}"]);
        }
        assert!(FrameDecoder::ndjson(3).feed(b"long").is_err());
        assert!(FrameDecoder::ndjson(4).feed(b"\xff\n").is_err());
    }
}
