use mue_core::{Error, Result};
use serde::{Deserialize, Serialize};

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct Candidate {
    pub commit: String,
    pub tree: String,
    pub revision: u64,
    pub workset: String,
    pub suite: String,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Verification {
    pub id: String,
    pub candidate: Candidate,
    pub passed: bool,
}

/// Publication uses host-produced facts, independent of generated Flow guards.
pub fn publication_gate(
    evidence: &Verification,
    current: &Candidate,
    quiescent: bool,
) -> Result<()> {
    if !quiescent {
        return Err(Error::new(
            "publish_busy",
            "required work and write effects must settle before publication",
        ));
    }
    if !evidence.passed || &evidence.candidate != current {
        return Err(Error::new(
            "publish_stale",
            "verification does not match the current candidate, requirements, or workset",
        ));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn publication_requires_every_identity_and_the_quiescent_barrier() {
        let candidate = Candidate {
            commit: "commit".into(),
            tree: "tree".into(),
            revision: 7,
            workset: "work".into(),
            suite: "checks".into(),
        };
        let evidence = Verification {
            id: "receipt".into(),
            candidate: candidate.clone(),
            passed: true,
        };
        publication_gate(&evidence, &candidate, true).unwrap();
        assert!(publication_gate(&evidence, &candidate, false).is_err());
        for changed in [
            Candidate {
                commit: "other".into(),
                ..candidate.clone()
            },
            Candidate {
                revision: 8,
                ..candidate.clone()
            },
            Candidate {
                workset: "new-task".into(),
                ..candidate.clone()
            },
            Candidate {
                suite: "weaker".into(),
                ..candidate.clone()
            },
        ] {
            assert!(publication_gate(&evidence, &changed, true).is_err());
        }
        assert!(
            publication_gate(
                &Verification {
                    passed: false,
                    ..evidence
                },
                &candidate,
                true
            )
            .is_err()
        );
    }
}
