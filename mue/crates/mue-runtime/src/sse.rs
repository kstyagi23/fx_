use mue_core::{Error, Result};

pub(crate) struct SseDecoder {
    line: Vec<u8>,
    data: Vec<u8>,
    limit: usize,
}

impl SseDecoder {
    pub fn new(limit: usize) -> Self {
        Self {
            line: Vec::new(),
            data: Vec::new(),
            limit,
        }
    }

    pub fn feed(&mut self, bytes: &[u8]) -> Result<Vec<String>> {
        let mut events = Vec::new();
        for &byte in bytes {
            if byte == b'\n' {
                self.finish_line(&mut events)?;
            } else {
                if self.line.len() + self.data.len() >= self.limit {
                    return Err(Error::new(
                        "stream_limit",
                        "SSE frame exceeds its byte limit",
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
        if self.line.is_empty() {
            self.dispatch(events)?;
        } else if self.line.starts_with(b"data:") {
            let start = if self.line.get(5) == Some(&b' ') {
                6
            } else {
                5
            };
            self.data.extend_from_slice(&self.line[start..]);
            self.data.push(b'\n');
        }
        self.line.clear();
        Ok(())
    }

    fn dispatch(&mut self, events: &mut Vec<String>) -> Result<()> {
        if self.data.is_empty() {
            return Ok(());
        }
        self.data.pop();
        let data = std::mem::take(&mut self.data);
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
            let mut decoder = SseDecoder::new(1024);
            let mut events = decoder.feed(&input[..split]).unwrap();
            events.extend(decoder.feed(&input[split..]).unwrap());
            events.extend(decoder.finish().unwrap());
            assert_eq!(events, vec!["{\"text\":\"héllo\"}", "a\nb"]);
        }
    }

    #[test]
    fn oversized_unterminated_frames_are_rejected() {
        let mut decoder = SseDecoder::new(16);
        assert_eq!(
            decoder
                .feed(b"data: 01234567890123456789")
                .unwrap_err()
                .code,
            "stream_limit"
        );
    }
}
