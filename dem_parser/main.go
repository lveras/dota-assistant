package main

import (
	"encoding/json"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"

	"github.com/dotabuff/manta"
	"github.com/dotabuff/manta/dota"
)

const (
	mapMinCoord = 8096.0
	mapMaxCoord = 24672.0
)

func normCoord(v float64, invert bool) int {
	pct := (v - mapMinCoord) / (mapMaxCoord - mapMinCoord)
	if invert {
		pct = 1.0 - pct
	}
	if pct < 0 {
		pct = 0
	}
	if pct > 1 {
		pct = 1
	}
	return int(math.Round(pct * 1000.0))
}

func getEntityXY(e *manta.Entity) (float64, float64, bool) {
	cx, ok1 := e.GetUint32("CBodyComponent.m_cellX")
	cy, ok2 := e.GetUint32("CBodyComponent.m_cellY")
	vx, _ := e.GetFloat32("CBodyComponent.m_vecX")
	vy, _ := e.GetFloat32("CBodyComponent.m_vecY")
	if ok1 && ok2 && (cx > 0 || cy > 0) {
		return float64(cx)*128.0 + float64(vx), float64(cy)*128.0 + float64(vy), true
	}
	return 0, 0, false
}

type KillEntry struct {
	Time int    `json:"time"`
	Key  string `json:"key"`
}

type PurchaseEntry struct {
	Time int    `json:"time"`
	Key  string `json:"key"`
}

type ItemUseEntry struct {
	Time           int    `json:"time"`
	Item           string `json:"item"`
	Target         string `json:"target,omitempty"`
	TargetIllusion bool   `json:"target_illusion,omitempty"`
}

type AbilityUseEntry struct {
	Time    int    `json:"time"`
	Ability string `json:"ability"`
	Target  string `json:"target,omitempty"`
}

type RuneEntry struct {
	Time int `json:"time"`
	Rune int `json:"rune"`
}

type StunOverlapEvent struct {
	T          int     `json:"t"`
	Caster     string  `json:"caster"`
	PrevCaster string  `json:"prev_caster"`
	Target     string  `json:"target"`
	Modifier   string  `json:"modifier"`
	OverlapSec float64 `json:"overlap_sec"`
}

type WardEntry struct {
	Time int `json:"time"`
}

type Objective struct {
	Time       int    `json:"time"`
	Type       string `json:"type"`
	Key        string `json:"key,omitempty"`
	PlayerSlot int    `json:"player_slot,omitempty"`
}

type TeamfightPlayer struct {
	Deaths    int            `json:"deaths"`
	Damage    int            `json:"damage"`
	GoldDelta int            `json:"gold_delta"`
	Killed    map[string]int `json:"killed"`
}

type Teamfight struct {
	Start   int               `json:"start"`
	End     int               `json:"end"`
	Players []TeamfightPlayer `json:"players"`
}

type MapFrame struct {
	T int        `json:"t"`
	P [10][3]int `json:"p"` // [x_0..1000, y_0..1000, alive_0_or_1]
}

type MapWard struct {
	Type     string `json:"type"` // "obs" | "sen"
	Team     int    `json:"team"` // 2=Radiant, 3=Dire
	X        int    `json:"x"`
	Y        int    `json:"y"`
	Start    int    `json:"start"`
	End      int    `json:"end"`
	Dewarded bool   `json:"dewarded"`
}

type MapTower struct {
	Kind        string `json:"kind"` // "tower" | "rax"
	Team        int    `json:"team"` // 2=Radiant, 3=Dire
	X           int    `json:"x"`
	Y           int    `json:"y"`
	DestroyedAt int    `json:"destroyed_at"` // -1 if still standing
}

type MapDeath struct {
	T      int    `json:"t"`
	Slot   int    `json:"slot"`
	Hero   string `json:"hero"`
	Killer string `json:"killer"`
	X      int    `json:"x"`
	Y      int    `json:"y"`
}

// DeathContext captura o contexto rico de cada morte (controlChain + economia + visão + smoke)
type DeathContext struct {
	T                  int      `json:"t"`
	Slot               int      `json:"slot"`
	Hero               string   `json:"hero"`
	Killer             string   `json:"killer"`
	X                  int      `json:"x"`
	Y                  int      `json:"y"`
	FirstDmgT          float64  `json:"first_dmg_t"`
	CombatDurSec       float64  `json:"combat_dur_sec"`
	BlockedSec         float64  `json:"blocked_sec"`
	UnblockedSec       float64  `json:"unblocked_sec"`
	ContinuousBlockEnd float64  `json:"continuous_block_end"`
	SilencedSec        float64  `json:"silenced_sec"`
	ControlNames       []string `json:"control_names,omitempty"`
	Mana               int      `json:"mana"`
	UnspentGold        int      `json:"unspent_gold"`
	NetWorth           int      `json:"net_worth"`
	CanAffordBuyback   bool     `json:"can_afford_buyback"`
	SmokeGank          bool     `json:"smoke_gank"`
	AlliesNearby       int      `json:"allies_nearby"`
	InAllyObs          bool     `json:"in_ally_obs"`
	InEnemyObs         bool     `json:"in_enemy_obs"`
}

type AllySaveEvent struct {
	T       int    `json:"t"`
	Saver   string `json:"saver"`
	Target  string `json:"target"`
	Ability string `json:"ability"`
	Saved   bool   `json:"saved"`
}

type MultiHeroUltEvent struct {
	T       int      `json:"t"`
	Caster  string   `json:"caster"`
	Ability string   `json:"ability"`
	Targets []string `json:"targets"`
}

type BuybackEvent struct {
	T    int    `json:"t"`
	Slot int    `json:"slot"`
	Hero string `json:"hero"`
}

type PlayerOut struct {
	PlayerSlot     int               `json:"player_slot"`
	AccountID      uint64            `json:"account_id"`
	Personaname    string            `json:"personaname,omitempty"`
	HeroID         int               `json:"hero_id"`
	HeroNPC        string            `json:"hero_npc,omitempty"`
	LaneRole       int               `json:"lane_role,omitempty"` // 1=Safe, 2=Mid, 3=Off
	Kills          int               `json:"kills"`
	Deaths         int               `json:"deaths"`
	Assists        int               `json:"assists"`
	LastHits       int               `json:"last_hits"`
	Denies         int               `json:"denies"`
	GoldPerMin     int               `json:"gold_per_min"`
	XpPerMin       int               `json:"xp_per_min"`
	HeroDamage     int               `json:"hero_damage"`
	TowerDamage    int               `json:"tower_damage"`
	ObsPlaced      int               `json:"obs_placed"`
	SenPlaced      int               `json:"sen_placed"`
	CampsStacked   int               `json:"camps_stacked"`
	RunesPicked    int               `json:"runes_picked"`
	LhT            []int             `json:"lh_t"`
	DnT            []int             `json:"dn_t"`
	GoldT          []int             `json:"gold_t"`
	XpT            []int             `json:"xp_t"`
	KillsLog       []KillEntry       `json:"kills_log"`
	PurchaseLog    []PurchaseEntry   `json:"purchase_log"`
	ItemUsesLog    []ItemUseEntry    `json:"item_uses_log"`
	AbilityUsesLog []AbilityUseEntry `json:"ability_uses_log"`
	RunesLog       []RuneEntry       `json:"runes_log"`
	ObsLog         []WardEntry       `json:"obs_log"`
	SenLog         []WardEntry       `json:"sen_log"`
	DamageTaken    map[string]int    `json:"damage_taken"`
}

type MatchOut struct {
	MatchID        uint64              `json:"match_id"`
	Duration       int                 `json:"duration"`
	GameMode       int                 `json:"game_mode"`
	RadiantWin     bool                `json:"radiant_win"`
	Version        int                 `json:"version"`
	Source         string              `json:"source"`
	RadiantGoldAdv []int               `json:"radiant_gold_adv"`
	Players        []PlayerOut         `json:"players"`
	Objectives     []Objective         `json:"objectives"`
	Teamfights     []Teamfight         `json:"teamfights"`
	MapFrames      []MapFrame          `json:"map_frames"`
	MapWards       []MapWard           `json:"map_wards"`
	MapTowers      []MapTower          `json:"map_towers"`
	MapDeaths      []MapDeath          `json:"map_deaths"`
	DeathContexts  []DeathContext      `json:"death_contexts"`
	AllySaves      []AllySaveEvent     `json:"ally_saves"`
	MultiHeroUlts  []MultiHeroUltEvent `json:"multi_hero_ults"`
	StunOverlaps   []StunOverlapEvent  `json:"stun_overlaps"`
	Buybacks       []BuybackEvent      `json:"buybacks"`
}

type rawDeath struct {
	Time        int
	TimeF       float64
	VictimNPC   string
	AttackerNPC string
	X           int
	Y           int
	Snap        [10][3]int // [mana, unspentGold, netWorth] for all 10 slots at death tick
	SmokeGank   bool
	FirstDmgF   float64
	BlockedSec  float64
	Unblocked   float64
	ContBlock   float64
	SilencedSec float64
	Controls    []string
}

type rawDamage struct {
	Time        int
	TimeF       float64
	AttackerNPC string
	TargetNPC   string
	Amount      int
}

type modInterval struct {
	Name        string
	Caster      string
	Target      string
	Start       float64
	End         float64 // -1 if still active
	BlocksItems bool
	IsSilence   bool
}

type rawSaveCandidate struct {
	TimeF   float64
	Saver   string
	Target  string
	Ability string
}

type rawBigHit struct {
	TimeF   float64
	Caster  string
	Ability string
	Target  string
}

type heroStatsBuf struct {
	HeroDamage     int
	TowerDamage    int
	ObsPlaced      int
	SenPlaced      int
	KillsLog       []KillEntry
	PurchaseLog    []PurchaseEntry
	ItemUsesLog    []ItemUseEntry
	AbilityUsesLog []AbilityUseEntry
	ObsLog         []WardEntry
	SenLog         []WardEntry
	DamageTaken    map[string]int
}

func getHeroBuf(m map[string]*heroStatsBuf, npc string) *heroStatsBuf {
	if b, ok := m[npc]; ok {
		return b
	}
	b := &heroStatsBuf{
		KillsLog:       []KillEntry{},
		PurchaseLog:    []PurchaseEntry{},
		ItemUsesLog:    []ItemUseEntry{},
		AbilityUsesLog: []AbilityUseEntry{},
		ObsLog:         []WardEntry{},
		SenLog:         []WardEntry{},
		DamageTaken:    map[string]int{},
	}
	m[npc] = b
	return b
}

func isBuildingTarget(tgt string, isBld bool) bool {
	if isBld {
		return true
	}
	return strings.Contains(tgt, "tower") ||
		strings.Contains(tgt, "rax") ||
		strings.Contains(tgt, "fort") ||
		strings.Contains(tgt, "filler") ||
		strings.Contains(tgt, "healers")
}

func ownerHeroForBuilding(att, dmgSrc string) string {
	if strings.HasPrefix(att, "npc_dota_hero_") {
		return att
	}
	if strings.HasPrefix(dmgSrc, "npc_dota_hero_") {
		return dmgSrc
	}
	prefixes := map[string]string{
		"npc_dota_shadow_shaman_ward":      "npc_dota_hero_shadow_shaman",
		"npc_dota_invoker_forged_spirit":   "npc_dota_hero_invoker",
		"npc_dota_lone_druid_bear":         "npc_dota_hero_lone_druid",
		"npc_dota_furion_treant":           "npc_dota_hero_furion",
		"npc_dota_venomancer_plague_ward":  "npc_dota_hero_venomancer",
		"npc_dota_witch_doctor_death_ward": "npc_dota_hero_witch_doctor",
		"npc_dota_pugna_nether_ward":       "npc_dota_hero_pugna",
		"npc_dota_lycan_wolf":              "npc_dota_hero_lycan",
		"npc_dota_warlock_golem":           "npc_dota_hero_warlock",
		"npc_dota_broodmother_spider":      "npc_dota_hero_broodmother",
		"npc_dota_enigma_eidolon":          "npc_dota_hero_enigma",
		"npc_dota_beastmaster_":            "npc_dota_hero_beastmaster",
		"npc_dota_visage_familiar":         "npc_dota_hero_visage",
	}
	for pref, hero := range prefixes {
		if strings.HasPrefix(att, pref) {
			return hero
		}
	}
	return ""
}

// Classifica modificadores que bloqueiam uso de itens (stuns/hex/mute/taunt/fear/sleep/cyclone/banish) vs silence
func classifyControlModifier(mod string) (blocksItems bool, isSilence bool) {
	m := strings.ToLower(mod)
	if m == "" || strings.Contains(m, "aura") && !strings.Contains(m, "chronosphere") {
		return false, false
	}
	// Hard disables e mutes que realmente impedem apertar BKB / Manta / Satanic
	hardKeywords := []string{
		"stun", "hex", "sheepstick", "voodoo", "bash", "shackle", "sleep", "nightmare",
		"cyclone", "eul", "tornado", "banish", "disruption", "astral_imprisonment",
		"black_hole", "chronosphere", "fiends_grip", "dismember", "flaming_lasso",
		"primal_roar", "ravage", "reverse_polarity", "winter_wyvern_winters_curse",
		"legion_commander_duel", "axe_berserkers_call", "taunt", "fear", "terrorize",
		"savage_roar", "sinister_gaze", "doom_bringer_doom", "mute", "cold_snap_freeze",
		"frostbite_stun", "stone_gaze_stone", "walrus_punch", "impale", "telekinesis",
		"earth_spike", "fissure", "avalanche", "hoof_stomp", "slithereen_crush",
		"storm_bolt", "wraithfire_blast", "chaos_bolt", "light_strike_array",
		"split_earth", "bushwhack", "dream_coil_stun", "pounce_stun", "ghostship_stun",
		"torrent_stun", "skewer", "suplex", "pulverize", "trample_stun",
		"static_storm_mute", "nullifier_mute", "shadow_shaman_shackles",
		"lion_impale", "nyx_assassin_impale", "sandking_burrowstrike",
		"tiny_toss", "faceless_void_time_lock", "spirit_breaker_greater_bash",
		"spirit_breaker_nether_strike", "magnataur_skewer", "pudge_dismember",
		"bane_fiends_grip", "enigma_black_hole_pull", "batrider_flaming_lasso",
		"crystal_maiden_frostbite_stun", "earthshaker_aftershock", "sven_storm_bolt",
		"tidehunter_ravage", "tusk_walrus_kick", "mars_spear_stun",
		"dark_willow_cursed_crown", "dark_willow_terrorize", "muerta_dead_shot_fear",
		"elder_titan_echo_stomp", "naga_siren_song_of_the_siren", "medusa_stone_gaze_stone",
		"obsidian_destroyer_astral", "shadow_demon_disruption", "outworld_astral",
		"abyssal", "skull_basher", "wind_waker", "aeon_disk",
	}
	for _, kw := range hardKeywords {
		if strings.Contains(m, kw) {
			return true, false
		}
	}
	// Silences bloqueiam skills mas NÃO bloqueiam itens (BKB/Manta)!
	silenceKeywords := []string{
		"silence", "orchid", "bloodthorn", "global_silence", "gust", "last_word",
		"static_storm", "smoke_screen", "ancient_seal", "crippling_fear",
		"waning_rift", "blood_rite", "doom_silence", "soul_burn",
	}
	for _, kw := range silenceKeywords {
		if strings.Contains(m, kw) {
			return false, true
		}
	}
	return false, false
}

// Habilidades e itens de save defensivo em aliados
func isSaveAction(name string) bool {
	n := strings.ToLower(name)
	saves := []string{
		"glimmer_cape", "force_staff", "hurricane_pike", "pavise", "solar_crest",
		"lotus_orb", "holy_locket", "mekansm", "guardian_greaves", "wind_waker",
		"dazzle_shallow_grave", "oracle_false_promise", "oracle_fates_edict",
		"shadow_demon_disruption", "obsidian_destroyer_astral_imprisonment",
		"abaddon_aphotic_shield", "omniknight_repel", "omniknight_guardian_angel",
		"tusk_snowball", "vengefulspirit_nether_swap", "pugna_decrepify",
		"winter_wyvern_cold_embrace", "ringmaster_the_box", "treant_living_armor",
		"chen_hand_of_god", "io_relocate", "phoenix_supernova", "snapfire_gobble_up",
		"legion_commander_press_the_attack", "undying_soul_rip", "io_tether",
	}
	for _, s := range saves {
		if strings.Contains(n, s) {
			return true
		}
	}
	return false
}

// Grandes ultimates/habilidades AoE de teamfight (inspirado em mcp-replay-dota2 fight_analyzer.py)
func bigTeamfightAbilityLabel(infName string) string {
	n := strings.ToLower(infName)
	table := map[string]string{
		"faceless_void_chronosphere": "Chronosphere",
		"enigma_black_hole":            "Black Hole",
		"magnataur_reverse_polarity":   "Reverse Polarity",
		"tidehunter_ravage":            "Ravage",
		"earthshaker_echo_slam":        "Echo Slam",
		"disruptor_static_storm":       "Static Storm",
		"warlock_rain_of_chaos":        "Chaotic Offering",
		"puck_dream_coil":              "Dream Coil",
		"mars_arena_of_blood":          "Arena of Blood",
		"treant_overgrowth":            "Overgrowth",
		"sandking_epicenter":           "Epicenter",
		"crystal_maiden_freezing_field": "Freezing Field",
		"phoenix_supernova":            "Supernova",
		"kunkka_ghostship":             "Ghostship",
		"dark_seer_vacuum":             "Vacuum",
		"dark_willow_terrorize":        "Terrorize",
		"silencer_global_silence":      "Global Silence",
		"axe_berserkers_call":          "Berserker's Call",
		"monkey_king_wukongs_command":  "Wukong's Command",
		"medusa_stone_gaze":            "Stone Gaze",
		"elder_titan_earth_splitter":   "Earth Splitter",
		"jakiro_macropyre":             "Macropyre",
		"lich_chain_frost":             "Chain Frost",
		"witch_doctor_death_ward":      "Death Ward",
	}
	for k, label := range table {
		if strings.Contains(n, k) {
			return label
		}
	}
	return ""
}

type timeSeg struct {
	s, e float64
}

func mergeAndMeasure(segs []timeSeg, winStart, winEnd float64) (total float64, contEnd float64) {
	if winEnd <= winStart || len(segs) == 0 {
		return 0, 0
	}
	clipped := make([]timeSeg, 0, len(segs))
	for _, sg := range segs {
		a := math.Max(sg.s, winStart)
		b := math.Min(sg.e, winEnd)
		if b > a {
			clipped = append(clipped, timeSeg{a, b})
		}
	}
	if len(clipped) == 0 {
		return 0, 0
	}
	sort.Slice(clipped, func(i, j int) bool { return clipped[i].s < clipped[j].s })
	merged := []timeSeg{clipped[0]}
	for _, sg := range clipped[1:] {
		last := &merged[len(merged)-1]
		if sg.s <= last.e+0.15 { // 150ms tolerance for back-to-back chain disables
			if sg.e > last.e {
				last.e = sg.e
			}
		} else {
			merged = append(merged, sg)
		}
	}
	for _, sg := range merged {
		total += sg.e - sg.s
	}
	last := merged[len(merged)-1]
	if winEnd-last.e <= 0.35 {
		contEnd = last.e - last.s
	}
	return math.Round(total*100) / 100, math.Round(contEnd*100) / 100
}

func getIntProp(e *manta.Entity, keys ...string) (int, bool) {
	for _, k := range keys {
		if v, ok := e.GetInt32(k); ok {
			return int(v), true
		}
		if v, ok := e.GetUint32(k); ok {
			return int(v), true
		}
	}
	return 0, false
}

func getFloatProp(e *manta.Entity, keys ...string) (float32, bool) {
	for _, k := range keys {
		if v, ok := e.GetFloat32(k); ok {
			return v, true
		}
	}
	return 0, false
}

func main() {
	if len(os.Args) < 2 {
		fmt.Fprintln(os.Stderr, "Uso: dem_parser <caminho_do_arquivo.dem>")
		os.Exit(1)
	}
	demPath := os.Args[1]
	f, err := os.Open(demPath)
	if err != nil {
		fmt.Fprintf(os.Stderr, "Erro abrindo %s: %v\n", demPath, err)
		os.Exit(1)
	}
	defer f.Close()

	p, err := manta.NewStreamParser(f)
	if err != nil {
		fmt.Fprintf(os.Stderr, "Erro criando parser: %v\n", err)
		os.Exit(1)
	}

	out := MatchOut{
		Version:        25,
		Source:         "local_dem",
		RadiantGoldAdv: []int{},
		Players:        make([]PlayerOut, 10),
		Objectives:     []Objective{},
		Teamfights:     []Teamfight{},
		MapFrames:      []MapFrame{},
		MapWards:       []MapWard{},
		MapTowers:      []MapTower{},
		MapDeaths:      []MapDeath{},
		DeathContexts:  []DeathContext{},
		AllySaves:      []AllySaveEvent{},
		MultiHeroUlts:  []MultiHeroUltEvent{},
		StunOverlaps:   []StunOverlapEvent{},
		Buybacks:       []BuybackEvent{},
	}

	base := filepath.Base(demPath)
	reID := regexp.MustCompile(`(\d{8,12})`)
	if m := reID.FindString(base); m != "" {
		if id, e := strconv.ParseUint(m, 10, 64); e == nil {
			out.MatchID = id
		}
	}

	for i := 0; i < 10; i++ {
		slot := i
		if i >= 5 {
			slot = 128 + (i - 5)
		}
		out.Players[i] = PlayerOut{
			PlayerSlot:     slot,
			LhT:            []int{},
			DnT:            []int{},
			GoldT:          []int{},
			XpT:            []int{},
			KillsLog:       []KillEntry{},
			PurchaseLog:    []PurchaseEntry{},
			ItemUsesLog:    []ItemUseEntry{},
			AbilityUsesLog: []AbilityUseEntry{},
			RunesLog:       []RuneEntry{},
			ObsLog:         []WardEntry{},
			SenLog:         []WardEntry{},
			DamageTaken:    map[string]int{},
		}
	}

	heroBufs := map[string]*heroStatsBuf{}
	npcToIdx := map[string]int{}
	gameStartTime := float32(-1)
	gameEndTime := float32(-1)
	lastSampleMin := -1
	lastMapFrameSec := -999
	curClockSec := 0

	var allDeaths []rawDeath
	var allDamages []rawDamage
	var allSaveCands []rawSaveCandidate
	var allBigHits []rawBigHit
	var gameRulesEnt, playerResEnt, dataRadEnt, dataDireEnt *manta.Entity

	// Rastreamento espacial + estado vivo (mana/ouro) por slot 0..9
	var heroLive [10][3]int // [x, y, alive]
	var heroMana [10]int
	heroEntToPlayerIdx := map[int32]int{}
	activeWards := map[int32]*MapWard{}
	towerMap := map[int32]*MapTower{}

	// Buffers de controle (modifier intervals) e smoke por herói
	heroMods := map[string][]*modInterval{}
	var allHardMods []*modInterval
	lastSmokeTime := map[string]float64{}
	lastHeroDmgTo := map[string][]float64{} // victimNPC -> timestamps of enemy hero damage

	p.Callbacks.OnCDemoFileInfo(func(m *dota.CDemoFileInfo) error {
		gi := m.GetGameInfo()
		if gi != nil && gi.GetDota() != nil {
			di := gi.GetDota()
			if di.GetMatchId() > 0 {
				out.MatchID = di.GetMatchId()
			}
			if di.GetGameMode() > 0 {
				out.GameMode = int(di.GetGameMode())
			}
			out.RadiantWin = di.GetGameWinner() == 2
			rIdx := 0
			dIdx := 5
			for _, pi := range di.GetPlayerInfo() {
				idx := -1
				if pi.GetGameTeam() == 2 && rIdx < 5 {
					idx = rIdx
					rIdx++
				} else if pi.GetGameTeam() == 3 && dIdx < 10 {
					idx = dIdx
					dIdx++
				}
				if idx >= 0 {
					sid := pi.GetSteamid()
					if sid > 76561197960265728 {
						out.Players[idx].AccountID = sid - 76561197960265728
					}
					if pn := pi.GetPlayerName(); pn != "" {
						out.Players[idx].Personaname = pn
					}
					hn := pi.GetHeroName()
					if hn != "" {
						out.Players[idx].HeroNPC = hn
						npcToIdx[hn] = idx
					}
				}
			}
		}
		if out.Duration == 0 && m.GetPlaybackTime() > 0 {
			out.Duration = int(m.GetPlaybackTime())
		}
		return nil
	})

	getGameClock := func() (int, bool) {
		gr := gameRulesEnt
		if gr == nil {
			return 0, false
		}
		gt, ok := getFloatProp(gr, "m_pGameRules.m_fGameTime", "dota_gamerules_data.m_fGameTime")
		if !ok {
			return 0, false
		}
		if gameStartTime <= 0 {
			return 0, false
		}
		return int(math.Floor(float64(gt - gameStartTime))), true
	}

	syncHeroHandles := func() {
		pr := playerResEnt
		if pr == nil {
			return
		}
		for i := 0; i < 10; i++ {
			pad := fmt.Sprintf("%04d", i)
			if h, ok := pr.GetUint32("m_vecPlayerTeamData." + pad + ".m_hSelectedHero"); ok && h != 0 && h != 16777215 {
				entIdx := int32(h & 0x3FFF)
				heroEntToPlayerIdx[entIdx] = i
			}
		}
	}

	readPlayerGoldNW := func(pIdx int) (unspent int, nw int) {
		var teamEnt *manta.Entity
		localIdx := pIdx
		if pIdx < 5 {
			teamEnt = dataRadEnt
		} else {
			teamEnt = dataDireEnt
			localIdx = pIdx - 5
		}
		if teamEnt == nil || localIdx < 0 || localIdx >= 5 {
			return 0, 0
		}
		lpad := fmt.Sprintf("%04d", localIdx)
		rel, _ := getIntProp(teamEnt, "m_vecDataTeam."+lpad+".m_iReliableGold")
		unrel, _ := getIntProp(teamEnt, "m_vecDataTeam."+lpad+".m_iUnreliableGold")
		nwVal, _ := getIntProp(teamEnt, "m_vecDataTeam."+lpad+".m_iNetWorth")
		return rel + unrel, nwVal
	}

	sampleStats := func(curMin int) {
		pr := playerResEnt
		dr := dataRadEnt
		dd := dataDireEnt
		if pr == nil {
			return
		}
		syncHeroHandles()
		for i := 0; i < 10; i++ {
			pad := fmt.Sprintf("%04d", i)
			if hid, ok := getIntProp(pr, "m_vecPlayerTeamData."+pad+".m_nSelectedHeroID"); ok && hid > 0 {
				out.Players[i].HeroID = hid
			}
			if sid, ok := pr.GetUint64("m_vecPlayerData." + pad + ".m_iPlayerSteamID"); ok && sid > 76561197960265728 {
				out.Players[i].AccountID = sid - 76561197960265728
			}
			if k, ok := getIntProp(pr, "m_vecPlayerTeamData."+pad+".m_iKills"); ok {
				out.Players[i].Kills = k
			}
			if d, ok := getIntProp(pr, "m_vecPlayerTeamData."+pad+".m_iDeaths"); ok {
				out.Players[i].Deaths = d
			}
			if a, ok := getIntProp(pr, "m_vecPlayerTeamData."+pad+".m_iAssists"); ok {
				out.Players[i].Assists = a
			}

			var teamEnt *manta.Entity
			localIdx := i
			if i < 5 {
				teamEnt = dr
			} else {
				teamEnt = dd
				localIdx = i - 5
			}
			if teamEnt != nil {
				lpad := fmt.Sprintf("%04d", localIdx)
				lh, _ := getIntProp(teamEnt, "m_vecDataTeam."+lpad+".m_iLastHitCount")
				dn, _ := getIntProp(teamEnt, "m_vecDataTeam."+lpad+".m_iDenyCount")
				if st, okSt := getIntProp(teamEnt, "m_vecDataTeam."+lpad+".m_iCampsStacked"); okSt && st > out.Players[i].CampsStacked {
					out.Players[i].CampsStacked = st
				}
				if st2, okSt2 := getIntProp(pr, "m_vecPlayerTeamData."+pad+".m_iCampsStacked"); okSt2 && st2 > out.Players[i].CampsStacked {
					out.Players[i].CampsStacked = st2
				}
				nw, _ := getIntProp(teamEnt, "m_vecDataTeam."+lpad+".m_iNetWorth")
				goldEarned, _ := getIntProp(teamEnt, "m_vecDataTeam."+lpad+".m_iTotalEarnedGold")
				xpEarned, _ := getIntProp(teamEnt, "m_vecDataTeam."+lpad+".m_iTotalEarnedXP")
				if goldEarned == 0 {
					goldEarned = nw
				}
				out.Players[i].LastHits = lh
				out.Players[i].Denies = dn

				for len(out.Players[i].LhT) <= curMin {
					out.Players[i].LhT = append(out.Players[i].LhT, lh)
					out.Players[i].DnT = append(out.Players[i].DnT, dn)
					out.Players[i].GoldT = append(out.Players[i].GoldT, goldEarned)
					out.Players[i].XpT = append(out.Players[i].XpT, xpEarned)
				}
			}
		}
	}

	p.OnEntity(func(e *manta.Entity, op manta.EntityOp) error {
		cn := e.GetClassName()
		eIdx := e.GetIndex()

		switch cn {
		case "CDOTAGamerulesProxy":
			gameRulesEnt = e
			if st, ok := getFloatProp(e, "m_pGameRules.m_flGameStartTime", "dota_gamerules_data.m_flGameStartTime"); ok && st > 0 {
				gameStartTime = st
			}
			if et, ok := getFloatProp(e, "m_pGameRules.m_flGameEndTime", "dota_gamerules_data.m_flGameEndTime"); ok && et > 0 {
				gameEndTime = et
			}
			if gm, ok := getIntProp(e, "m_pGameRules.m_iGameMode", "dota_gamerules_data.m_iGameMode"); ok && gm > 0 {
				out.GameMode = gm
			}
			return nil
		case "CDOTA_PlayerResource":
			playerResEnt = e
			syncHeroHandles()
			return nil
		case "CDOTA_DataRadiant":
			dataRadEnt = e
			return nil
		case "CDOTA_DataDire":
			dataDireEnt = e
			return nil
		}

		// Heróis (posições XY + vida + mana)
		if strings.HasPrefix(cn, "CDOTA_Unit_Hero_") {
			if rep, ok := e.GetUint32("m_hReplicatingOtherHeroModel"); ok && rep != 16777215 && rep != 0 {
				return nil
			}
			pIdx, ok := heroEntToPlayerIdx[eIdx]
			if !ok {
				if pid, ok2 := getIntProp(e, "m_nPlayerOwnerID", "m_iPlayerID"); ok2 && pid >= 0 && pid < 10 {
					pIdx = pid
					heroEntToPlayerIdx[eIdx] = pIdx
					ok = true
				}
			}
			if ok && pIdx >= 0 && pIdx < 10 {
				if x, y, okXY := getEntityXY(e); okXY {
					hp, _ := getIntProp(e, "m_iHealth")
					alive := 0
					if hp > 0 {
						alive = 1
					}
					heroLive[pIdx] = [3]int{normCoord(x, false), normCoord(y, true), alive}
				}
				if mana, okM := getFloatProp(e, "m_flMana"); okM {
					heroMana[pIdx] = int(math.Round(float64(mana)))
				}
			}
			return nil
		}

		// Wards (Observer e Sentry)
		if cn == "CDOTA_NPC_Observer_Ward" || cn == "CDOTA_NPC_Observer_Ward_TrueSight" {
			wType := "obs"
			if cn == "CDOTA_NPC_Observer_Ward_TrueSight" {
				wType = "sen"
			}
			if op.Flag(manta.EntityOpDeleted) {
				if w, exists := activeWards[eIdx]; exists {
					w.End = curClockSec
					dur := w.End - w.Start
					if (w.Type == "obs" && dur < 345) || (w.Type == "sen" && dur < 405) {
						w.Dewarded = true
					}
					out.MapWards = append(out.MapWards, *w)
					delete(activeWards, eIdx)
				}
				return nil
			}
			if _, exists := activeWards[eIdx]; !exists {
				if x, y, okXY := getEntityXY(e); okXY {
					team, _ := getIntProp(e, "m_iTeamNum")
					if team == 2 || team == 3 {
						activeWards[eIdx] = &MapWard{
							Type:  wType,
							Team:  team,
							X:     normCoord(x, false),
							Y:     normCoord(y, true),
							Start: curClockSec,
							End:   -1,
						}
					}
				}
			}
			return nil
		}

		// Torres e Barracks
		if cn == "CDOTA_BaseNPC_Tower" || cn == "CDOTA_BaseNPC_Barracks" {
			kind := "tower"
			if cn == "CDOTA_BaseNPC_Barracks" {
				kind = "rax"
			}
			if op.Flag(manta.EntityOpDeleted) {
				if tw, exists := towerMap[eIdx]; exists && tw.DestroyedAt < 0 {
					tw.DestroyedAt = curClockSec
				}
				return nil
			}
			tw, exists := towerMap[eIdx]
			if !exists {
				if x, y, okXY := getEntityXY(e); okXY {
					team, _ := getIntProp(e, "m_iTeamNum")
					if team == 2 || team == 3 {
						tw = &MapTower{
							Kind:        kind,
							Team:        team,
							X:           normCoord(x, false),
							Y:           normCoord(y, true),
							DestroyedAt: -1,
						}
						towerMap[eIdx] = tw
					}
				}
			}
			if tw != nil && tw.DestroyedAt < 0 {
				if hp, okHP := getIntProp(e, "m_iHealth"); okHP && hp <= 0 && curClockSec > 10 {
					tw.DestroyedAt = curClockSec
				}
			}
		}
		return nil
	})

	// 3. Combat Log
	p.Callbacks.OnCMsgDOTACombatLogEntry(func(m *dota.CMsgDOTACombatLogEntry) error {
		ts := float64(m.GetTimestamp())
		clockF := ts
		if gameStartTime > 0 {
			clockF = ts - float64(gameStartTime)
		}
		clock := int(math.Round(clockF))
		curClockSec = clock

		if gameStartTime > 0 && clock >= 0 {
			curMin := clock / 60
			if curMin > lastSampleMin {
				lastSampleMin = curMin
				sampleStats(curMin)
			}
			if clock-lastMapFrameSec >= 2 {
				lastMapFrameSec = clock
				out.MapFrames = append(out.MapFrames, MapFrame{T: clock, P: heroLive})
			}
		}

		lookup := func(idx uint32) string {
			s, ok := p.LookupStringByIndex("CombatLogNames", int32(idx))
			if !ok {
				return ""
			}
			return s
		}

		attName := lookup(m.GetAttackerName())
		tgtName := lookup(m.GetTargetName())
		dmgSrcName := lookup(m.GetDamageSourceName())
		infName := lookup(m.GetInflictorName())
		val := int(m.GetValue())

		attIsHero := strings.HasPrefix(attName, "npc_dota_hero_")
		tgtIsHero := strings.HasPrefix(tgtName, "npc_dota_hero_")

		switch m.GetType() {
		case dota.DOTA_COMBATLOG_TYPES_DOTA_COMBATLOG_DAMAGE:
			if attIsHero && tgtIsHero && attName != tgtName && !m.GetIsTargetIllusion() && !m.GetIsAttackerIllusion() {
				getHeroBuf(heroBufs, attName).HeroDamage += val
				getHeroBuf(heroBufs, tgtName).DamageTaken[attName] += val
				allDamages = append(allDamages, rawDamage{Time: clock, TimeF: clockF, AttackerNPC: attName, TargetNPC: tgtName, Amount: val})
				// Registra timestamp de dano recebido pela vítima (para first_dmg_t e saves)
				if val >= 20 {
					arr := lastHeroDmgTo[tgtName]
					arr = append(arr, clockF)
					if len(arr) > 40 {
						arr = arr[len(arr)-40:]
					}
					lastHeroDmgTo[tgtName] = arr
				}
				// Registra hits de grandes ultimates AoE
				if lbl := bigTeamfightAbilityLabel(infName); lbl != "" {
					allBigHits = append(allBigHits, rawBigHit{TimeF: clockF, Caster: attName, Ability: lbl, Target: tgtName})
				}
			} else if isBuildingTarget(tgtName, m.GetIsTargetBuilding()) && val > 0 {
				if owner := ownerHeroForBuilding(attName, dmgSrcName); owner != "" {
					getHeroBuf(heroBufs, owner).TowerDamage += val
				}
			}

		case dota.DOTA_COMBATLOG_TYPES_DOTA_COMBATLOG_DEATH:
			if tgtIsHero && !m.GetIsTargetIllusion() {
				if attIsHero && attName != tgtName {
					getHeroBuf(heroBufs, attName).KillsLog = append(getHeroBuf(heroBufs, attName).KillsLog, KillEntry{
						Time: clock,
						Key:  tgtName,
					})
				}
				dx, dy := 500, 500
				if lx := m.GetLocationX(); lx != 0 {
					dx = normCoord(float64(lx)+16384.0, false)
					dy = normCoord(float64(m.GetLocationY())+16384.0, true)
				}

				// Calcula janela de combate [firstDmgF, clockF] nos últimos 12s
				firstDmgF := clockF
				if dmgs := lastHeroDmgTo[tgtName]; len(dmgs) > 0 {
					for _, dt := range dmgs {
						if dt >= clockF-12.0 && dt <= clockF {
							if dt < firstDmgF {
								firstDmgF = dt
							}
						}
					}
				}
				if clockF-firstDmgF < 0.5 {
					firstDmgF = math.Max(0, clockF-3.0)
				}

				// Fecha modificadores abertos e mede tempo bloqueado vs livre (controlChain)
				hardSegs := []timeSeg{}
				silSegs := []timeSeg{}
				ctrlSet := map[string]bool{}
				ctrlNames := []string{}
				for _, mi := range heroMods[tgtName] {
					end := mi.End
					if end < 0 {
						end = clockF
					}
					if end < firstDmgF-0.2 || mi.Start > clockF {
						continue
					}
					if mi.BlocksItems {
						hardSegs = append(hardSegs, timeSeg{mi.Start, end})
						clean := strings.TrimPrefix(mi.Name, "modifier_")
						if !ctrlSet[clean] && len(ctrlNames) < 4 {
							ctrlSet[clean] = true
							ctrlNames = append(ctrlNames, clean)
						}
					} else if mi.IsSilence {
						silSegs = append(silSegs, timeSeg{mi.Start, end})
					}
				}
				combatDur := math.Round((clockF-firstDmgF)*100) / 100
				blockedSec, contBlock := mergeAndMeasure(hardSegs, firstDmgF, clockF)
				silencedSec, _ := mergeAndMeasure(silSegs, firstDmgF, clockF)
				unblocked := math.Max(0, math.Round((combatDur-blockedSec)*100)/100)

				// Verifica se o assassino estava sob Smoke recentemente
				smoked := false
				if st, ok := lastSmokeTime[attName]; ok && clockF-st <= 14.0 {
					smoked = true
				}

				// Captura snapshot de mana, ouro parado e net worth dos 10 jogadores no exato tick da morte
				var snap [10][3]int
				for si := 0; si < 10; si++ {
					ug, nw := readPlayerGoldNW(si)
					snap[si] = [3]int{heroMana[si], ug, nw}
				}

				allDeaths = append(allDeaths, rawDeath{
					Time:        clock,
					TimeF:       clockF,
					VictimNPC:   tgtName,
					AttackerNPC: attName,
					X:           dx,
					Y:           dy,
					Snap:        snap,
					SmokeGank:   smoked,
					FirstDmgF:   math.Round(firstDmgF*100) / 100,
					BlockedSec:  blockedSec,
					Unblocked:   unblocked,
					ContBlock:   contBlock,
					SilencedSec: silencedSec,
					Controls:    ctrlNames,
				})
				// Fecha modificadores abertos na morte
				for _, mi := range heroMods[tgtName] {
					if mi.End < 0 {
						mi.End = clockF
					}
				}
				heroMods[tgtName] = nil
			} else if strings.Contains(tgtName, "tower") || strings.Contains(tgtName, "rax") || strings.Contains(tgtName, "fort") {
				out.Objectives = append(out.Objectives, Objective{
					Time: clock,
					Type: "building_kill",
					Key:  tgtName,
				})
			} else if strings.Contains(tgtName, "roshan") {
				out.Objectives = append(out.Objectives, Objective{
					Time: clock,
					Type: "CHAT_MESSAGE_ROSHAN_KILL",
				})
			} else if strings.Contains(tgtName, "miniboss") {
				out.Objectives = append(out.Objectives, Objective{
					Time: clock,
					Type: "tormentor_kill",
					Key:  attName,
				})
			} else if strings.Contains(tgtName, "courier") {
				out.Objectives = append(out.Objectives, Objective{
					Time: clock,
					Type: "courier_kill",
					Key:  tgtName,
				})
			}

		case dota.DOTA_COMBATLOG_TYPES_DOTA_COMBATLOG_PURCHASE:
			if tgtIsHero {
				itemKey := strings.TrimPrefix(lookup(m.GetValue()), "item_")
				if itemKey == "" || itemKey == "dota_unknown" {
					itemKey = strings.TrimPrefix(infName, "item_")
				}
				if itemKey != "" && itemKey != "dota_unknown" {
					hb := getHeroBuf(heroBufs, tgtName)
					hb.PurchaseLog = append(hb.PurchaseLog, PurchaseEntry{
						Time: clock,
						Key:  itemKey,
					})
					if itemKey == "ward_observer" {
						hb.ObsPlaced++
						hb.ObsLog = append(hb.ObsLog, WardEntry{Time: clock})
					} else if itemKey == "ward_sentry" {
						hb.SenPlaced++
						hb.SenLog = append(hb.SenLog, WardEntry{Time: clock})
					}
				}
			}

		case dota.DOTA_COMBATLOG_TYPES_DOTA_COMBATLOG_ITEM:
			if attIsHero && !m.GetIsAttackerIllusion() {
				itemKey := strings.TrimPrefix(infName, "item_")
				if itemKey != "" && itemKey != "dota_unknown" {
					tgt := ""
					tgtIllu := false
					if tgtIsHero {
						tgt = tgtName
						tgtIllu = m.GetIsTargetIllusion()
					}
					hb := getHeroBuf(heroBufs, attName)
					hb.ItemUsesLog = append(hb.ItemUsesLog, ItemUseEntry{
						Time:           clock,
						Item:           itemKey,
						Target:         tgt,
						TargetIllusion: tgtIllu,
					})
					// Verifica candidato a Clutch Save em aliado diferente
					if tgtIsHero && !tgtIllu && tgtName != attName && isSaveAction(itemKey) {
						allSaveCands = append(allSaveCands, rawSaveCandidate{
							TimeF:   clockF,
							Saver:   attName,
							Target:  tgtName,
							Ability: itemKey,
						})
					}
				}
			}

		case dota.DOTA_COMBATLOG_TYPES_DOTA_COMBATLOG_ABILITY:
			if attIsHero && !m.GetIsAttackerIllusion() {
				if infName != "" && infName != "dota_unknown" && !strings.HasPrefix(infName, "plus_") && !strings.HasPrefix(infName, "seasonal_") && infName != "ability_capture" && infName != "twin_gate_portal_warp" {
					tgt := ""
					if tgtIsHero && !m.GetIsTargetIllusion() {
						tgt = tgtName
					}
					hb := getHeroBuf(heroBufs, attName)
					hb.AbilityUsesLog = append(hb.AbilityUsesLog, AbilityUseEntry{
						Time:    clock,
						Ability: infName,
						Target:  tgt,
					})
				}
				if tgtIsHero && !m.GetIsTargetIllusion() && tgtName != attName && isSaveAction(infName) {
					allSaveCands = append(allSaveCands, rawSaveCandidate{
						TimeF:   clockF,
						Saver:   attName,
						Target:  tgtName,
						Ability: infName,
					})
				}
			}

		case dota.DOTA_COMBATLOG_TYPES_DOTA_COMBATLOG_MODIFIER_ADD:
			if tgtIsHero && !m.GetIsTargetIllusion() {
				// Rastreia Smoke of Deceit (para identificar ganks de Smoke)
				if strings.Contains(infName, "smoke_of_deceit") {
					lastSmokeTime[tgtName] = clockF
				}
				// Rastreia debuffs de controle no alvo
				if attName != tgtName {
					blk, sil := classifyControlModifier(infName)
					if blk || sil {
						mi := &modInterval{
							Name:        infName,
							Caster:      attName,
							Target:      tgtName,
							Start:       clockF,
							End:         -1,
							BlocksItems: blk,
							IsSilence:   sil,
						}
						list := heroMods[tgtName]
						list = append(list, mi)
						if len(list) > 50 {
							list = list[len(list)-50:]
						}
						heroMods[tgtName] = list
						if blk && attIsHero && !m.GetIsAttackerIllusion() {
							allHardMods = append(allHardMods, mi)
						}
					}
					// Registra multi-hero hits de grandes ultimates de controle (Chrono, Black Hole, RP, Ravage, etc.)
					if attIsHero && !m.GetIsAttackerIllusion() {
						if lbl := bigTeamfightAbilityLabel(infName); lbl != "" {
							allBigHits = append(allBigHits, rawBigHit{TimeF: clockF, Caster: attName, Ability: lbl, Target: tgtName})
						}
					}
				}
				// Registra debuffs de itens ativos (Halberd, Skypiercer, Hex, Orchid, Nullifier, Abyssal)
				if attIsHero && attName != tgtName {
					if strings.Contains(infName, "heavens_halberd") ||
						strings.Contains(infName, "skypiercer") ||
						strings.Contains(infName, "sheepstick") ||
						strings.Contains(infName, "orchid") ||
						strings.Contains(infName, "bloodthorn") ||
						strings.Contains(infName, "nullifier") ||
						strings.Contains(infName, "abyssal") {
						hb := getHeroBuf(heroBufs, attName)
						hb.ItemUsesLog = append(hb.ItemUsesLog, ItemUseEntry{
							Time:   clock,
							Item:   "debuff:" + infName,
							Target: tgtName,
						})
					}
				}
			}

		case dota.DOTA_COMBATLOG_TYPES_DOTA_COMBATLOG_MODIFIER_REMOVE:
			if tgtIsHero && !m.GetIsTargetIllusion() {
				if strings.Contains(infName, "smoke_of_deceit") {
					lastSmokeTime[tgtName] = clockF
				}
				if list := heroMods[tgtName]; len(list) > 0 {
					for i := len(list) - 1; i >= 0; i-- {
						if list[i].Name == infName && list[i].End < 0 {
							list[i].End = clockF
							break
						}
					}
				}
			}

		case dota.DOTA_COMBATLOG_TYPES_DOTA_COMBATLOG_BUYBACK:
			pid := val
			if pid >= 0 && pid < 10 {
				slot := pid
				if pid >= 5 {
					slot = 128 + (pid - 5)
				}
				out.Buybacks = append(out.Buybacks, BuybackEvent{
					T:    clock,
					Slot: slot,
					Hero: tgtName,
				})
			}
		}
		return nil
	})

	p.Callbacks.OnCDOTAUserMsg_ChatEvent(func(m *dota.CDOTAUserMsg_ChatEvent) error {
		clock, _ := getGameClock()
		pid := int(m.GetPlayerid_1())
		switch m.GetType() {
		case dota.DOTA_CHAT_MESSAGE_CHAT_MESSAGE_AEGIS:
			slot := pid
			if pid >= 5 {
				slot = 128 + (pid - 5)
			}
			out.Objectives = append(out.Objectives, Objective{
				Time:       clock,
				Type:       "CHAT_MESSAGE_AEGIS",
				PlayerSlot: slot,
			})
		case dota.DOTA_CHAT_MESSAGE_CHAT_MESSAGE_MINIBOSS_KILL:
			slot := pid
			if pid >= 5 {
				slot = 128 + (pid - 5)
			}
			out.Objectives = append(out.Objectives, Objective{
				Time:       clock,
				Type:       "tormentor_kill",
				PlayerSlot: slot,
			})
		case dota.DOTA_CHAT_MESSAGE_CHAT_MESSAGE_COURIER_LOST:
			out.Objectives = append(out.Objectives, Objective{
				Time:       clock,
				Type:       "courier_kill",
				PlayerSlot: pid,
			})
		case dota.DOTA_CHAT_MESSAGE_CHAT_MESSAGE_RUNE_PICKUP, dota.DOTA_CHAT_MESSAGE_CHAT_MESSAGE_RUNE_BOTTLE:
			if pid >= 0 && pid < 10 {
				out.Players[pid].RunesPicked++
				out.Players[pid].RunesLog = append(out.Players[pid].RunesLog, RuneEntry{
					Time: clock,
					Rune: int(m.GetValue()),
				})
			}
		}
		return nil
	})

	if err := p.Start(); err != nil {
		fmt.Fprintf(os.Stderr, "Erro durante parse: %v\n", err)
		os.Exit(1)
	}

	if gameStartTime > 0 && gameEndTime > gameStartTime {
		out.Duration = int(math.Round(float64(gameEndTime - gameStartTime)))
	} else if lastSampleMin > 0 {
		out.Duration = lastSampleMin * 60
	}
	if lastSampleMin >= 0 {
		sampleStats(lastSampleMin + 1)
	}

	// Fecha wards ainda vivas no fim do jogo
	for _, w := range activeWards {
		w.End = out.Duration
		out.MapWards = append(out.MapWards, *w)
	}
	sort.Slice(out.MapWards, func(i, j int) bool { return out.MapWards[i].Start < out.MapWards[j].Start })

	// Salva torres e barracks
	for _, tw := range towerMap {
		out.MapTowers = append(out.MapTowers, *tw)
	}

	mins := float64(out.Duration) / 60.0
	if mins < 1 {
		mins = 1
	}

	maxMinLen := 0
	for i := 0; i < 10; i++ {
		hn := out.Players[i].HeroNPC
		if hb, ok := heroBufs[hn]; ok {
			out.Players[i].HeroDamage = hb.HeroDamage
			out.Players[i].TowerDamage = hb.TowerDamage
			out.Players[i].ObsPlaced = hb.ObsPlaced
			out.Players[i].SenPlaced = hb.SenPlaced
			out.Players[i].KillsLog = hb.KillsLog
			out.Players[i].PurchaseLog = hb.PurchaseLog
			out.Players[i].ItemUsesLog = hb.ItemUsesLog
			out.Players[i].AbilityUsesLog = hb.AbilityUsesLog
			out.Players[i].ObsLog = hb.ObsLog
			out.Players[i].SenLog = hb.SenLog
			out.Players[i].DamageTaken = hb.DamageTaken
		}
	}

	// Inferência espacial de LaneRole (1=Safe, 2=Mid, 3=Off) pelos MapFrames de 1:30 a 8:00 (igual roleFromReplay.js)
	for i := 0; i < 10; i++ {
		topVotes, midVotes, botVotes := 0, 0, 0
		isRad := i < 5
		for _, fr := range out.MapFrames {
			if fr.T < 90 || fr.T > 480 {
				continue
			}
			pt := fr.P[i]
			if pt[2] == 0 || (pt[0] == 0 && pt[1] == 0) {
				continue
			}
			x, y := pt[0], pt[1]
			// Ignora base/fonte (Radiant ~ (80,920), Dire ~ (920,80))
			if (isRad && x < 230 && y > 770) || (!isRad && x > 770 && y < 230) {
				continue
			}
			sumXY := x + y
			if sumXY >= 810 && sumXY <= 1190 {
				midVotes++
			} else if sumXY < 810 {
				topVotes++
			} else {
				botVotes++
			}
		}
		if midVotes >= topVotes && midVotes >= botVotes && midVotes > 0 {
			out.Players[i].LaneRole = 2 // Mid
		} else if topVotes >= botVotes && topVotes > 0 {
			if isRad {
				out.Players[i].LaneRole = 3 // Radiant Top = Offlane
			} else {
				out.Players[i].LaneRole = 1 // Dire Top = Safelane
			}
		} else if botVotes > 0 {
			if isRad {
				out.Players[i].LaneRole = 1 // Radiant Bot = Safelane
			} else {
				out.Players[i].LaneRole = 3 // Dire Bot = Offlane
			}
		}
	}

	// Detecta Stun Stacking (sobreposição >= 1.0s entre dois hard disables aliados no mesmo inimigo)
	sort.Slice(allHardMods, func(i, j int) bool { return allHardMods[i].Start < allHardMods[j].Start })
	for i := 0; i < len(allHardMods); i++ {
		prev := allHardMods[i]
		pEnd := prev.End
		if pEnd < 0 || pEnd-prev.Start > 12.0 {
			continue
		}
		c1Idx, ok1 := npcToIdx[prev.Caster]
		t1Idx, okT := npcToIdx[prev.Target]
		if !ok1 || !okT || (c1Idx < 5) == (t1Idx < 5) {
			continue
		}
		for j := i + 1; j < len(allHardMods); j++ {
			cur := allHardMods[j]
			if cur.Start >= pEnd {
				break
			}
			if cur.Target != prev.Target || cur.Caster == prev.Caster {
				continue
			}
			c2Idx, ok2 := npcToIdx[cur.Caster]
			if !ok2 || (c2Idx < 5) != (c1Idx < 5) {
				continue
			}
			cEnd := cur.End
			if cEnd < 0 || cEnd-cur.Start > 12.0 {
				cEnd = math.Min(pEnd, cur.Start+3.0)
			}
			if cur.Start >= prev.Start+0.25 {
				overlap := math.Min(pEnd, cEnd) - cur.Start
				if overlap >= 1.0 {
					out.StunOverlaps = append(out.StunOverlaps, StunOverlapEvent{
						T:          int(math.Round(cur.Start)),
						Caster:     cur.Caster,
						PrevCaster: prev.Caster,
						Target:     cur.Target,
						Modifier:   strings.TrimPrefix(cur.Name, "modifier_"),
						OverlapSec: math.Round(overlap*100) / 100,
					})
					break
				}
			}
		}
	}

	for i := 0; i < 10; i++ {
		if len(out.Players[i].GoldT) > 0 {
			finalG := out.Players[i].GoldT[len(out.Players[i].GoldT)-1]
			out.Players[i].GoldPerMin = int(math.Round(float64(finalG) / mins))
			if len(out.Players[i].GoldT) > maxMinLen {
				maxMinLen = len(out.Players[i].GoldT)
			}
		}
		if len(out.Players[i].XpT) > 0 {
			finalX := out.Players[i].XpT[len(out.Players[i].XpT)-1]
			out.Players[i].XpPerMin = int(math.Round(float64(finalX) / mins))
		}
	}

	// Atualiza nomes de herói nos Buybacks agora que npcToIdx está completo
	for bi := range out.Buybacks {
		if out.Buybacks[bi].Hero == "" || !strings.HasPrefix(out.Buybacks[bi].Hero, "npc_dota_hero_") {
			slot := out.Buybacks[bi].Slot
			idx := slot
			if slot >= 128 {
				idx = 5 + (slot - 128)
			}
			if idx >= 0 && idx < 10 {
				out.Buybacks[bi].Hero = out.Players[idx].HeroNPC
			}
		}
	}

	// Vantagem de ouro Radiant - Dire por minuto
	for mIdx := 0; mIdx < maxMinLen; mIdx++ {
		rSum, dSum := 0, 0
		for i := 0; i < 5; i++ {
			if mIdx < len(out.Players[i].GoldT) {
				rSum += out.Players[i].GoldT[mIdx]
			}
		}
		for i := 5; i < 10; i++ {
			if mIdx < len(out.Players[i].GoldT) {
				dSum += out.Players[i].GoldT[mIdx]
			}
		}
		out.RadiantGoldAdv = append(out.RadiantGoldAdv, rSum-dSum)
	}

	// Popula MapDeaths e DeathContexts completos (com aliados próximos e visão de Observer aliada/inimiga!)
	for _, d := range allDeaths {
		if vIdx, ok := npcToIdx[d.VictimNPC]; ok {
			x, y := d.X, d.Y
			var frame *MapFrame
			if len(out.MapFrames) > 0 {
				fi := sort.Search(len(out.MapFrames), func(i int) bool { return out.MapFrames[i].T >= d.Time-1 })
				if fi >= len(out.MapFrames) {
					fi = len(out.MapFrames) - 1
				}
				if fi >= 0 {
					frame = &out.MapFrames[fi]
					if x == 500 && y == 500 {
						x = frame.P[vIdx][0]
						y = frame.P[vIdx][1]
					}
				}
			}

			// Conta aliados vivos a <= 2200 unidades (~133 em escala 0..1000)
			alliesNear := 0
			victimIsRad := vIdx < 5
			if frame != nil {
				for oIdx := 0; oIdx < 10; oIdx++ {
					if oIdx == vIdx || (oIdx < 5) != victimIsRad {
						continue
					}
					if frame.P[oIdx][2] == 1 {
						dx := float64(frame.P[oIdx][0] - x)
						dy := float64(frame.P[oIdx][1] - y)
						if math.Hypot(dx, dy) <= 135.0 {
							alliesNear++
						}
					}
				}
			}

			// Checa se havia Observer Ward aliada ou inimiga a <= 1600 unidades (~97 em escala 0..1000)
			inAllyObs := false
			inEnemyObs := false
			vTeam := 2
			if !victimIsRad {
				vTeam = 3
			}
			for _, w := range out.MapWards {
				if w.Type != "obs" {
					continue
				}
				if d.Time >= w.Start && (w.End < 0 || d.Time <= w.End) {
					dist := math.Hypot(float64(w.X-x), float64(w.Y-y))
					if dist <= 100.0 {
						if w.Team == vTeam {
							inAllyObs = true
						} else {
							inEnemyObs = true
						}
					}
				}
			}

			pMana := d.Snap[vIdx][0]
			pGold := d.Snap[vIdx][1]
			pNW := d.Snap[vIdx][2]
			bbCost := 200 + (pNW / 13)
			canBB := pGold >= bbCost && pNW > 0

			out.MapDeaths = append(out.MapDeaths, MapDeath{
				T:      d.Time,
				Slot:   out.Players[vIdx].PlayerSlot,
				Hero:   d.VictimNPC,
				Killer: d.AttackerNPC,
				X:      x,
				Y:      y,
			})
			out.DeathContexts = append(out.DeathContexts, DeathContext{
				T:                  d.Time,
				Slot:               out.Players[vIdx].PlayerSlot,
				Hero:               d.VictimNPC,
				Killer:             d.AttackerNPC,
				X:                  x,
				Y:                  y,
				FirstDmgT:          d.FirstDmgF,
				CombatDurSec:       math.Round((d.TimeF-d.FirstDmgF)*100) / 100,
				BlockedSec:         d.BlockedSec,
				UnblockedSec:       d.Unblocked,
				ContinuousBlockEnd: d.ContBlock,
				SilencedSec:        d.SilencedSec,
				ControlNames:       d.Controls,
				Mana:               pMana,
				UnspentGold:        pGold,
				NetWorth:           pNW,
				CanAffordBuyback:   canBB,
				SmokeGank:          d.SmokeGank,
				AlliesNearby:       alliesNear,
				InAllyObs:          inAllyObs,
				InEnemyObs:         inEnemyObs,
			})
		}
	}

	// Compila AllySaves reais (aliado do mesmo time estava tomando dano inimigo nos últimos 4s e sobreviveu 6s depois!)
	for _, sc := range allSaveCands {
		sIdx, okS := npcToIdx[sc.Saver]
		tIdx, okT := npcToIdx[sc.Target]
		if !okS || !okT || (sIdx < 5) != (tIdx < 5) {
			continue
		}
		inDanger := false
		for _, dm := range allDamages {
			if dm.TargetNPC == sc.Target && dm.TimeF >= sc.TimeF-4.0 && dm.TimeF <= sc.TimeF+0.5 {
				inDanger = true
				break
			}
		}
		if !inDanger {
			continue
		}
		diedAfter := false
		for _, d := range allDeaths {
			if d.VictimNPC == sc.Target && d.TimeF >= sc.TimeF && d.TimeF <= sc.TimeF+6.0 {
				diedAfter = true
				break
			}
		}
		out.AllySaves = append(out.AllySaves, AllySaveEvent{
			T:       int(math.Round(sc.TimeF)),
			Saver:   sc.Saver,
			Target:  sc.Target,
			Ability: sc.Ability,
			Saved:   !diedAfter,
		})
	}

	// Compila MultiHeroUlts (grandes habilidades atingindo 2+ inimigos em janela de 3.5s)
	sort.Slice(allBigHits, func(i, j int) bool { return allBigHits[i].TimeF < allBigHits[j].TimeF })
	usedBig := make([]bool, len(allBigHits))
	for i := 0; i < len(allBigHits); i++ {
		if usedBig[i] {
			continue
		}
		base := allBigHits[i]
		cIdx, okC := npcToIdx[base.Caster]
		if !okC {
			continue
		}
		tgts := map[string]bool{}
		if tIdx, okT := npcToIdx[base.Target]; okT && (cIdx < 5) != (tIdx < 5) {
			tgts[base.Target] = true
		}
		usedBig[i] = true
		for j := i + 1; j < len(allBigHits); j++ {
			if allBigHits[j].TimeF-base.TimeF > 3.5 {
				break
			}
			if allBigHits[j].Caster == base.Caster && allBigHits[j].Ability == base.Ability {
				usedBig[j] = true
				if tIdx, okT := npcToIdx[allBigHits[j].Target]; okT && (cIdx < 5) != (tIdx < 5) {
					tgts[allBigHits[j].Target] = true
				}
			}
		}
		if len(tgts) >= 2 {
			tList := make([]string, 0, len(tgts))
			for k := range tgts {
				tList = append(tList, k)
			}
			sort.Strings(tList)
			out.MultiHeroUlts = append(out.MultiHeroUlts, MultiHeroUltEvent{
				T:       int(math.Round(base.TimeF)),
				Caster:  base.Caster,
				Ability: base.Ability,
				Targets: tList,
			})
		}
	}

	// 4. Teamfights
	sort.Slice(allDeaths, func(i, j int) bool { return allDeaths[i].Time < allDeaths[j].Time })
	i := 0
	for i < len(allDeaths) {
		j := i + 1
		for j < len(allDeaths) && allDeaths[j].Time-allDeaths[j-1].Time <= 15 {
			j++
		}
		if j-i >= 3 {
			start := allDeaths[i].Time
			end := allDeaths[j-1].Time
			tf := Teamfight{
				Start:   start,
				End:     end,
				Players: make([]TeamfightPlayer, 10),
			}
			for k := 0; k < 10; k++ {
				tf.Players[k] = TeamfightPlayer{Killed: map[string]int{}}
			}
			for k := i; k < j; k++ {
				d := allDeaths[k]
				if vIdx, ok := npcToIdx[d.VictimNPC]; ok {
					tf.Players[vIdx].Deaths++
				}
				if aIdx, ok := npcToIdx[d.AttackerNPC]; ok {
					tf.Players[aIdx].Killed[d.VictimNPC]++
				}
			}
			for _, dm := range allDamages {
				if dm.Time >= start-10 && dm.Time <= end+5 {
					if aIdx, ok := npcToIdx[dm.AttackerNPC]; ok {
						tf.Players[aIdx].Damage += dm.Amount
					}
				}
			}
			out.Teamfights = append(out.Teamfights, tf)
		}
		i = j
	}

	enc := json.NewEncoder(os.Stdout)
	if err := enc.Encode(out); err != nil {
		fmt.Fprintf(os.Stderr, "Erro serializando JSON: %v\n", err)
		os.Exit(1)
	}
}
