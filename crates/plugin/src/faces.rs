//! Lip sync, game thread: shows the audio thread's frames ([`vc_dsp::mouth`]) on the faces, when
//! their sound reaches the ear. Each value goes to a graph variable of VoiceChatFace.archive
//! (`vc_*`, 0 = the game's own face), through the same anim input events the game's scripts use.

use std::sync::{LazyLock, Mutex};
use std::time::Instant;

use red4ext_rs::types::{CName, EntityId, GameInstance, Ref};
use red4ext_rs::{InvokeError, ScriptClass, call, class_kind};
use vc_dsp::mouth::{Frame, HOLDS, TRACK_NAMES, TRACKS};

use crate::game::{Entity, PlayerPuppet};
use crate::state::{Face, Shared};

pub struct GameObject;

unsafe impl ScriptClass for GameObject {
    type Kind = class_kind::Scripted;
    const NAME: &'static str = "gameObject";
}

static NAMES: LazyLock<[CName; TRACKS]> = LazyLock::new(|| TRACK_NAMES.map(CName::new));

/// How much of the face underneath gives way, as the game's lipsync does it ([`HOLDS`]): minus the
/// pose it mirrors, minus a share of muzzleLips. (variable, pose index, share)
static HOLD: LazyLock<Vec<(CName, Option<usize>, f32)>> = LazyLock::new(|| {
    let index = |name: &str| TRACK_NAMES.iter().position(|t| *t == name);
    HOLDS.iter().map(|(var, pose, share)| (CName::new(var), index(pose), *share)).collect()
});
static MUZZLE: LazyLock<usize> =
    LazyLock::new(|| TRACK_NAMES.iter().position(|t| *t == "vc_muzzle_lips").expect("vc_muzzle_lips"));

// The copies of our V the game draws instead of her: the apartment mirror's reflection (an
// NPCPuppet, record *_tpp_female_v / *_tpp_male_v) and the photo mode puppet. The CET mod hands
// them over as they appear; its hooks run on other threads than the game frame, hence the mutex.
static OWN_COPIES: Mutex<Vec<u64>> = Mutex::new(Vec::new());

pub fn add_own_copy(id: EntityId) {
    let id = u64::from(id);
    let mut c = OWN_COPIES.lock().unwrap_or_else(|e| e.into_inner());
    if !c.contains(&id) {
        c.push(id);
    }
}

fn find(id: u64) -> Option<Ref<GameObject>> {
    let e = call!("ScriptGameInstance"::"FindEntityByID" (GameInstance::new(), EntityId::from(id)) -> Ref<Entity>).ok()?;
    e.cast::<GameObject>().filter(|e| !e.is_null())
}

/// Our V's faces: her puppet and the copies of her that still exist (the gone ones are dropped).
pub fn me_targets() -> Result<Vec<Ref<GameObject>>, InvokeError> {
    let mut out = Vec::with_capacity(2);
    let player = call!("GetPlayer;GameInstance" (GameInstance::new()) -> Ref<PlayerPuppet>)?;
    out.extend(player.cast::<GameObject>().filter(|p| !p.is_null()));
    let ids = OWN_COPIES.lock().unwrap_or_else(|e| e.into_inner()).clone();
    let mut gone = Vec::new();
    for id in ids {
        match find(id) {
            Some(copy) => out.push(copy),
            None => gone.push(id),
        }
    }
    if !gone.is_empty() {
        OWN_COPIES.lock().unwrap_or_else(|e| e.into_inner()).retain(|i| !gone.contains(i));
    }
    Ok(out)
}

/// Every game frame: the newest due frame of each face.
pub fn tick(shared: &Shared) {
    let now = Instant::now();
    let due: Vec<(Face, Frame)> = {
        let mut faces = shared.lock(&shared.faces);
        let due = faces
            .iter_mut()
            .filter_map(|(face, q)| {
                let mut last = None;
                while q.front().is_some_and(|(t, _)| *t <= now) {
                    last = q.pop_front().map(|(_, f)| f);
                }
                last.map(|f| (*face, f))
            })
            .collect();
        faces.retain(|_, q| !q.is_empty());
        due
    };
    for (face, frame) in due {
        if let Err(e) = show(shared, face, &frame) {
            crate::log_once(if face == Face::Me { "lip_sync (own V)" } else { "lip_sync" }, &e);
        }
    }
}

fn show(shared: &Shared, face: Face, frame: &Frame) -> Result<(), InvokeError> {
    let mut targets = Vec::with_capacity(4);
    match face {
        Face::Speaker(id) => {
            let body = shared.lock(&shared.speakers).get(&id).map_or(0, |s| s.body);
            if body == 0 {
                return Ok(());
            }
            let e = call!("ScriptGameInstance"::"FindEntityByID" (GameInstance::new(), EntityId::from(body)) -> Ref<Entity>)?;
            targets.push(e.cast::<GameObject>().unwrap_or_default());
        }
        Face::Me => targets.extend(me_targets()?),
    }
    // Script statics go by their full name (name;parameter types).
    for target in targets.into_iter().filter(|t| !t.is_null()) {
        let holds = HOLD.iter().map(|(name, pose, share)| (name, -pose.map_or(0.0, |i| frame[i]) - share * frame[*MUZZLE]));
        for (name, value) in NAMES.iter().zip(frame.iter().copied()).chain(holds) {
            call!("entAnimationControllerComponent"::"SetInputFloat;GameObjectCNameFloat" (target.clone(), *name, value) -> ())?;
        }
    }
    Ok(())
}
