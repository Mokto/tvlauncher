use super::{Backend, Item, SubRow, SubSel, Tracks};
use crate::data::{write_private, DIR};
use crate::lang::canon;
use serde_json::{json, Value};
use std::io;

pub(super) struct Remember {
    path: String,
    item: Value,
}

impl Remember {
    pub(super) fn new(root: &str, it: &Item, spec: &str) -> Option<Self> {
        let item = match &it.backend {
            Backend::Jellyfin(cfg) => json!(["jf", cfg.server_id, cfg.user_id, it.id]),
            Backend::Plex(_) => json!(["plex", spec.strip_prefix("plex:")?.split_once(':')?.0, it.id]),
        };
        Some(Self {
            path: format!("{root}{DIR}/subtitle-choices.json"),
            item,
        })
    }

    fn read(&self) -> io::Result<Vec<Value>> {
        match std::fs::read(&self.path) {
            Ok(bytes) => Ok(serde_json::from_slice(&bytes)?),
            Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(vec![]),
            Err(e) => Err(e),
        }
    }

    pub(super) fn restore(&self, tracks: &Tracks) -> Option<(Option<SubSel>, Option<SubSel>)> {
        let rows = self.read().ok()?;
        let row = rows.iter().rev().find(|r| r["item"] == self.item)?;
        let main = row.get("primary")?;
        if main.is_null() {
            return Some((None, None));
        }
        let primary = Some(find_track(tracks, main)?);
        let second = find_track(tracks, &row["secondary"]).filter(|&s| tracks.allows_second(primary, s));
        Some((primary, second))
    }

    pub(super) fn save(&self, tracks: &Tracks, primary: Option<SubSel>, second: Option<SubSel>) -> io::Result<()> {
        let main = match primary {
            Some(sel) => match tracks.subtitle(sel) {
                Some(track) => track_id(track),
                None => return Ok(()),
            },
            None => Value::Null,
        };
        let second = second
            .filter(|&s| tracks.allows_second(primary, s))
            .and_then(|s| tracks.subtitle(s))
            .map(track_id);
        let record = json!({"item": self.item, "primary": main, "secondary": second});
        let mut rows = self.read()?;
        if rows.last() == Some(&record) {
            return Ok(());
        }
        rows.retain(|r| r["item"] != self.item);
        rows.push(record);
        rows.drain(..rows.len().saturating_sub(256));
        write_private(&self.path, &serde_json::to_vec(&rows)?)
    }
}

fn track_id(s: &SubRow) -> Value {
    json!({"index": s.index, "server": s.server, "lang": canon(&s.lang), "label": s.label, "format": s.format})
}

fn find_track(tracks: &Tracks, saved: &Value) -> Option<SubSel> {
    let mut matching = tracks.subs.iter().filter(|s| {
        saved["lang"].as_str().is_some_and(|lang| canon(&s.lang) == lang)
            && saved["label"] == s.label
            && saved["format"] == s.format
    });
    if let Some(exact) = matching
        .clone()
        .find(|s| saved["index"] == s.index && saved["server"] == s.server)
    {
        return Some(exact.selection());
    }
    let only = matching.next()?;
    matching.next().is_none().then(|| only.selection())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sub(index: i64, server: bool, lang: &str, sdh: bool) -> SubRow {
        SubRow::new(index, server, lang, false, sdh, "", "SRT")
    }

    #[test]
    fn restored_subtitle_is_exact_or_unambiguous() {
        let saved = track_id(&sub(3, false, "fre", false));
        let mut tracks = Tracks {
            subs: vec![
                sub(3, false, "eng", false),
                sub(4, true, "fr", true),
                sub(5, true, "fra", false),
            ],
            ..Tracks::default()
        };
        assert_eq!(find_track(&tracks, &saved), Some(tracks.subs[2].selection()));
        tracks.subs.push(sub(6, false, "fr", false));
        assert_eq!(find_track(&tracks, &saved), None);
        tracks.subs.push(sub(3, false, "fr", false));
        assert_eq!(find_track(&tracks, &saved), Some(tracks.subs[4].selection()));
    }
}
