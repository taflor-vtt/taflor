// @ts-check
import { MARKER_KIND } from "./objects/kindIds.js";
import { Access } from "./access.js";
import { AccessDialog } from "./AccessDialog.js";
import { AddMenu } from "./AddMenu.js";
import { perBatch } from "./batch.js";
import { Camera, insideScrollable } from "./Camera.js";
import { CharacterPanel, sheetTarget, vitalsPage } from "./CharacterPanel.js";
import { CharactersDrawer } from "./CharactersDrawer.js";
import { takeCapabilities } from "./clientHost.js";
import { Cloth } from "./Cloth.js";
import { ClothPattern } from "./ClothPattern.js";
import { setSkinPattern } from "./clothPatterns.js";
import { CombatTracker } from "./CombatTracker.js";
import { ContextMenu } from "./ContextMenu.js";
import { DiceLog } from "./DiceLog.js";
import { DiceRoller } from "./DiceRoller.js";
import { ERROR } from "./errorCodes.js";
import { TableSkin } from "./skin.js";
import { ReplaceDialog } from "./ReplaceDialog.js";
import { KeepAsPrompt, UploadDialog } from "./UploadDialog.js";
import { DicePanel } from "./DicePanel.js";
import { DiceTray } from "./DiceTray.js";
import { CursorSection } from "./CursorSection.js";
import { applyEffectClasses, effectEnabled, EFFECTS_EVENT, effectsReduced, motionReduced, onMotionReducedChange } from "./effectSettings.js";
import { CursorShare, GhostCursors, shareCursor } from "./GhostCursors.js";
import { GmActions, IMAGE_KINDS } from "./GmActions.js";
import { Drawers } from "./Drawers.js";
import { Hud } from "./Hud.js";
import { Mounts } from "./plugins/mounts.js";
import { CORE_OWNER, registries } from "./plugins/registry.js";
import { t } from "./i18n.js";
import { ImageEffects } from "./ImageEffects.js";
import { ImageOverlays } from "./ImageOverlays.js";
import { InitiativePrompt } from "./InitiativePrompt.js";
import { alreadyKept, keepLabel, keepTargets, keptByLibraries, keptInfo, libraryErrorText } from "./library.js";
import { LibraryPicker } from "./LibraryPicker.js";
import { Inspector } from "./Inspector.js";
import { LooksPanel } from "./LooksPanel.js";
import { MapPanel } from "./MapPanel.js";
import { Marquee } from "./Marquee.js";
import { MasterLock } from "./MasterLock.js";
import { round2 } from "./math.js";
import { battlemapAt, freeDrop, snapDrop, snapMove } from "./objects/grid.js";
import { NoteObject } from "./objects/NoteObject.js";
import { isLabel, LABEL_STYLE, NOTE_SIZES, readNoteLook } from "./objects/noteStyles.js";
import { nextToken, ownTokens } from "./myTokens.js";
import { ObjectStore } from "./ObjectStore.js";
import { OffscreenObjects } from "./OffscreenObjects.js";
import { PATH_KIND } from "./objects/pathData.js";
import { kindDef } from "./objects/registry.js";
import { Pings } from "./Ping.js";
import { PropLayer } from "./PropLayer.js";
import { MOTION, uncoveredArea } from "./PropMotion.js";
import { PropPicker } from "./PropPicker.js";
import { PressGuard } from "./pressGuard.js";
import { RememberedLooks } from "./rememberedLooks.js";
import { propLibrary } from "./props/library.js";
import { Rulers } from "./Ruler.js";
import { markerGroups, SavedViewsMenu } from "./SavedViewsMenu.js";
import { TableMenu } from "./TableMenu.js";
import { Selection } from "./Selection.js";
import { rotatedBounds } from "./selectionGeometry.js";
import { SettingsDialog } from "./SettingsDialog.js";
import { Showcase } from "./Showcase.js";
import { StepArrows } from "./StepArrows.js";
import { TableEffects } from "./TableEffects.js";
import { soundGate } from "./SoundGate.js";
import { readHealth } from "./objects/token.js";
import { CHARACTER_KINDS, FOE_KINDS, isCharacter, sameSource, SOURCE_KINDS, sourceIdOf, sourceKind, sourceOf, sourceRef } from "./objectSource.js";
import { TokenObject } from "./objects/TokenObject.js";
import { TokenMotionController } from "./TokenMotionController.js";
import { IMAGE_FRAMES } from "./objects/imageFrames.js";
import { ImageObject } from "./objects/ImageObject.js";
import { tokenLooks } from "./objects/tokenFrames.js";
import { TOKEN_OVERLAYS } from "./objects/tokenOverlays.js";
import { TokenPicker } from "./TokenPicker.js";
import { Tools } from "./tools.js";
import { isTouch, TouchGestures, touchTarget } from "./TouchGestures.js";
import { TouchTaps } from "./TouchTaps.js";
import { LAYERS } from "./types.js";
import { Transformer } from "./Transformer.js";
import { div } from "./ui.js";
import { guardFileDrops, Uploader } from "./Uploader.js";
import { setUserColor, setUserColors, userColor } from "./userColors.js";
import { setUserTrail, setUserTrails } from "./userTrails.js";
import { bindTableHooks, frozenCopy, hooks } from "./plugins/hooks.js";

/** @typedef {import("./types.js").Sync} Sync */
/** @typedef {import("./types.js").Layer} Layer */
/** @typedef {import("./types.js").Transform} Transform */
/** @typedef {import("./types.js").Player} Player */
/** @typedef {import("./types.js").ClientHost} ClientHost */
/** @typedef {import("./types.js").PluginLockEntry} PluginLockEntry */
/** @typedef {import("./types.js").OwnCharacter} OwnCharacter */
/** @typedef {import("./objects/TableObject.js").TableObject} TableObject */

/** Layers from bottom to top. */
const ZOOM_STEP = 1.25;
/** At most this many objects go in one `object.convert` (the server's `convert.MAX_CONVERT`). */
const MAX_CONVERT = 50;
/** "Go to my token" zooms in until the token is at least this wide on screen (CSS px). */
const MY_TOKEN_MIN_PX = 56;
/** Arrow keys, WASD and hjkl pan this fast (screen px/s), with Shift `KEY_PAN_FAST`. */
const KEY_PAN_SPEED = 600;
/**
 * Whether an element is shown: `checkVisibility`, or where a browser lacks it (Safari before
 * 17.4) its layout box and computed visibility.
 * @param {HTMLElement} element
 */
function shown(element) {
  if (typeof element.checkVisibility === "function") return element.checkVisibility();
  const style = getComputedStyle(element);
  return style.display !== "none" && style.visibility !== "hidden" && element.getClientRects().length > 0;
}

/** Table chrome that covers the world where it is shown: panels, side panels, the HUD bar. */
const TABLE_CHROME = ".table-panel, .table-hud__bar, .table-character-panel.is-open, .table-combat, .table-dice-log, .table-measure-bar";
/** A die or toss refused for going too fast says so once in this while (ms); so does a refused toss. */
const THROTTLE_TOAST_MS = 2500;
/** How long the message stays that players could see an upload meant to be hidden. */
const NOT_HIDDEN_TOAST_MS = 30000;
const KEY_PAN_FAST = 1800;
/**
 * Direction the view moves for each pan key (the camera moves the other way), by `event.code`:
 * the key's position, so AZERTY gets ZQSD and Shift does not change the key on keyup. Bare
 * letters are reserved for panning; other table shortcuts take a modifier (M is older; R and
 * the digits go to the die under the mouse, the plugin dice's `DiceKeys`, and pan nothing).
 */
const KEY_PAN_DIRECTIONS = {
  ArrowLeft: [-1, 0],
  ArrowRight: [1, 0],
  ArrowUp: [0, -1],
  ArrowDown: [0, 1],
  KeyA: [-1, 0],
  KeyD: [1, 0],
  KeyW: [0, -1],
  KeyS: [0, 1],
  KeyH: [-1, 0],
  KeyL: [1, 0],
  KeyK: [0, -1],
  KeyJ: [0, 1],
};
/** Offset in world px between copies pasted again at the same spot. */
const PASTE_CASCADE = 32;
/** The server copies at most this many objects per request. */
const MAX_COPY = 50;
/** Custom clipboard type next to `text/plain`, with the same JSON. */
const OBJECTS_MIME = "application/x-taflor-table-objects";
/** World size of a new note, as the server's default. */
const NOTE_SIZE = { width: 240, height: 180 };
/** A new text label's box holds about 16 letters a line of its text size. */
const LABEL_LETTERS = 16;

/**
 * The core's groups of the "Add" menu and their headings, in menu order: pieces on the table,
 * notes and media, what marks or measures it, and content prepared elsewhere (the host's
 * libraries). `_mountCore` registers them (`ui.addMenu` groups, order 10, 20, ...).
 * @type {Readonly<Record<string, import("./i18n.js").LabelKey>>}
 */
export const ADD_GROUPS = Object.freeze({
  pieces: "add.group.pieces",
  content: "add.group.content",
  mark: "add.group.mark",
  sources: "add.group.sources",
  documents: "add.group.documents",
});
/** Elements inside the table that handle their own pointer input. */
const INTERACTIVE = "button, input, select, textarea, label, a, [contenteditable='true'], [contenteditable='plaintext-only']";

/**
 * The virtual table: builds the DOM inside the root element and wires camera, store, sync,
 * selection, transformer and uploader together.
 *
 * What the user sees and may do is `access`'s to say (access.js); `_applyAccess` puts its answers
 * on the HUD, the tools and the objects whenever they change. While it is read-only (a viewer, a
 * preview, a locked table) every press pans, nothing selects, pings, measures, rolls or opens a
 * menu, and the HUD keeps the camera controls; a viewer gets the "View only" badge next to them.
 * "denied", or the socket's 4403 close, shows the `AccessDialog` instead of connecting.
 */
export class Table {
  /**
   * @param {HTMLElement} root
   * @param {{sync: Sync, host: ClientHost, plugins?: PluginLockEntry[]}} options  `sync`: the
   *   transport (a socket, or the offline table); `host`: what the page's host offers (SPEC §3.5,
   *   `clientHost.js`), a missing provider hiding its feature; `plugins`: the enabled plugin lock.
   *   The identity's `locked`: the page says the table opens locked (a master plot's table for its
   *   GM): it is, from here on, before any state
   */
  constructor(root, { sync, host, plugins = [] }) {
    this.root = root;
    this.sync = sync;
    this.host = host;
    this.plugins = plugins;
    const { identity } = host;
    const role = identity.me.role;
    /** @type {AccessDialog | null} built when access is denied */
    this.accessDialog = null;
    /** The GM's access dialog of a document, from its first opening. @type {import("./sheets/DocAccessDialog.js").DocAccessDialog | null} */
    this.docAccessDialog = null;
    this._dialogLinks = { loginUrl: identity.loginUrl, backUrl: identity.backUrl };
    // A viewer or a preview has nothing to roll, no sheets to open, no preferences to save.
    const watching = role === "viewer" || role === "preview";
    const sheets = watching ? undefined : host.sheets;
    const myCharacters = watching ? [] : identity.myActors;
    const prefs = watching ? null : host.prefs;
    /** What the user sees and may do here; every gate asks it and follows its `change`. */
    const locked = identity.me.locked === true;
    this.access = new Access({ role: role || null, locked });
    const players = identity.members.filter((member) => member.role === "player").map((member) => ({ user_id: member.userId, name: member.name }));
    /** Display names of the campaign's players ("mara (Sir Aldric)") for ping labels. */
    this.playerNames = new Map(players.map((player) => [player.user_id, player.name]));
    /** The user's own characters: a player may open only these in the character panel. */
    this.myCharacters = myCharacters;
    root.classList.add("table-root");
    /** The page's skin (`host.theme.skin`): its tokens and stylesheet, once its plugin registers it. */
    this.skin = new TableSkin(root, registries.registry("skins"), host.theme?.skin ?? "", {
      changed: () => {
        this._refreshFog();
        this._applySkinDefaults();
        this.characterPanel?.theme(this.sheetTheme());
      },
    });

    this.viewport = div("table-viewport");
    this.viewport.tabIndex = 0;
    this.viewport.setAttribute("aria-label", t("table.aria"));
    /** Background dots: their own compositor layer, moved by the camera like the world. */
    this.dots = div("table-dots");
    this.world = div("table-world");
    /** @type {Record<string, HTMLElement>} */
    this.layers = {};
    for (const layer of LAYERS) {
      this.layers[layer] = div(`table-layer table-layer--${layer}`);
      this.world.append(this.layers[layer]);
    }
    this.overlay = div("table-overlay");
    /** The box selection with the mouse; its box is the overlay's first child. */
    this.marquee = new Marquee(this);
    /** @type {Pings | null} set right after the camera exists */
    this.pings = null;
    /** The world rectangle a running `glideTo` ends on, or null. */
    /** @type {{x: number, y: number, width: number, height: number} | null} */
    this._glideTarget = null;
    this.viewport.append(this.dots, this.world, div("table-vignette"), this.overlay);
    root.append(this.viewport);

    this.camera = new Camera(this.viewport, this.world, this.dots);
    /** The table cloth beneath the dot grid: colour and optional image. */
    this.cloth = new Cloth({ viewport: this.viewport, camera: this.camera });
    this.viewport.prepend(this.cloth.element);
    /** A bundled pattern over the cloth's colour and cover image. */
    this.clothPattern = new ClothPattern({ viewport: this.viewport, camera: this.camera });
    this.cloth.element.after(this.clothPattern.element);
    /** The animated effect over the table (rain, fog, ...), when the GM chose one. */
    this.effects = new TableEffects({ viewport: this.viewport, world: this.world, camera: this.camera });
    this.pings = new Pings({ overlay: this.overlay, camera: this.camera });
    /** Everyone else's mouse pointers, while the GM shares them (`table.settings.cursors`). */
    this.ghostCursors = new GhostCursors({ overlay: this.overlay, camera: this.camera });
    /** Whether the table shares ghost cursors (the GM's switch). */
    this.cursorsOn = true;
    /** Whether the connection is up: the user's pointer is only sent then. */
    this._online = false;
    /** @type {import("./types.js").SyncStatus} */
    this._syncStatus = "connecting";
    /** Sends the user's own pointer, unless the table is read-only or they switched it off here. */
    this.cursorShare = new CursorShare({
      viewport: this.viewport,
      camera: this.camera,
      send: (x, y) => this.sync.cursor(x, y),
      leave: () => this.sync.cursorLeave(),
      allowed: () => this._online && this.cursorsOn && !this.access.readOnly && shareCursor(),
    });
    this.store = new ObjectStore(this.access);
    /** Dragged tokens show a ghost; drops and others' moves glide, with their mover's trail. */
    this.tokenMotion = new TokenMotionController({
      store: this.store,
      world: this.world,
      scale: () => this.camera.scale,
      // A selected, hovered or pinned token's frame and controls follow its shown position.
      onFrame: (ids) => { if (ids.some((id) => this.transformer?.showsControlsFor(id))) this.transformer.scheduleUpdate(); },
    });
    window.addEventListener("pagehide", (event) => {
      if (event.persisted) this.tokenMotion.clear();
      else this.tokenMotion.destroy();
    });
    /** Animated effects on single images and battlemaps (`data.effect`). */
    this.imageEffects = new ImageEffects({ store: this.store, camera: this.camera });
    /** Pauses the animations of objects well outside the view. */
    this.offscreen = new OffscreenObjects({ store: this.store, camera: this.camera });
    /** The 3D props: one three.js canvas between the objects and the tokens layer. */
    this.propLayer = new PropLayer({
      world: this.world,
      viewport: this.viewport,
      camera: this.camera,
      store: this.store,
      before: this.layers.tokens,
      poolsBefore: this.layers.objects,
      // Others' tosses fly here while the switch is on (and effects are not reduced).
      tossEnabled: () => effectEnabled("toss"),
    });
    /**
     * Measuring lines: the ruler tool's (the measure plugin's, which its kind's `attach` brings),
     * everyone else's and a dragged token's trail.
     */
    this.rulers = new Rulers({
      overlay: this.overlay,
      camera: this.camera,
      objects: () => this.store.all().map((object) => object.data),
    });

    this.selection = new Selection(`table-selection-mode:${window.location.pathname}`);
    /** The mount points of the chrome (SPEC §7.9): the core's entries and the plugins'. */
    this.mounts = new Mounts();
    /** The tool chain (SPEC §7.8): presses, keys and Escape go through its tools in order. */
    this.tools = new Tools();
    /** The plugins' overlays on images and maps, and the points on them (`ctx.ui.imageOverlay`). */
    this.imageOverlays = new ImageOverlays({
      store: this.store,
      camera: this.camera,
      access: this.access,
      registry: this.mounts.imageOverlays,
      busy: () => !!this.tools.active || !!this._spaceHeld || !!this.transformer?.isActive || this.camera.isPanning || !!this.marquee?.active,
    });
    this.hud = new Hud(root, {
      onZoomIn: () => this._zoomStep(ZOOM_STEP),
      onZoomOut: () => this._zoomStep(1 / ZOOM_STEP),
      onFit: () => this.fitAll(),
      onEnableSound: () => soundGate.unlock(),
      onToggleCharacter: () => this.toggleMyCharacter(),
      onPortrait: () => {
        const [character] = this.myCharacters;
        if (character) this.showPrivatePortrait(character.id);
      },
      onGoToMyToken: () => this.goToMyToken(),
      onViews: () => (this.savedViewsMenu.enabled ? this.savedViewsMenu.toggle() : this.goToStartView()),
      onToggleDiceLog: () => this.diceLog?.toggle(),
      onToggleSelectionMode: () => this.selection.setMode(this.selection.mode === "tokens" ? "all" : "tokens"),
    });
    this.selection.on("mode", () => this._showSelectionMode());
    this._showSelectionMode();
    /** A master plot's table starts locked for its GM: the card to unlock it, the pill to lock again. */
    this.masterLock = new MasterLock({ root, access: this.access, locked });
    /** @type {import("./types.js").StartView | null} where the camera starts, see `goToStartView` */
    this.startView = null;
    /** @type {import("./types.js").SavedView[]} the user's own named views (`state.saved_views`) */
    this.savedViews = [];
    this.savedViewsMenu = new SavedViewsMenu(root, this.hud.views, {
      go: (view) => this.goToView(view),
      save: (name) => this.saveView(name),
      rename: (id, name) => this._setSavedViews(this.savedViews.map((view) => (view.id === id ? { ...view, name } : view))),
      remove: (id) => this._setSavedViews(this.savedViews.filter((view) => view.id !== id)),
      setStart: (view) => this.setStartView(view),
      current: () => this.currentView(),
      // The GMs' markers (`gm_user_ids`, and a GM's own), the players', then everyone else's.
      markers: () => markerGroups(this.markerViews?.entries() ?? [], this.playerNames, userColor,
        new Set([...host.identity.gmIds, ...(this.access.isGm && this.access.userId != null ? [this.access.userId] : [])])),
      goToMarker: (id) => this.markerViews?.go(id),
    });
    this.transformer = new Transformer({
      overlay: this.overlay,
      camera: this.camera,
      store: this.store,
      selection: this.selection,
      sync,
      canEdit: (object) => this.access.mayEdit(object),
      canEditContent: (object) => this.access.mayEditContent(object),
      snap: (object, box, free) => this._snap(object, box, free),
      // The private viewer's button beside a selected or hovered character, foe or pet token.
      portrait: {
        allowed: (object) => this._portraitAllowed(object),
        open: (object) => this.showPrivatePortrait(sourceIdOf(object.data, CHARACTER_KINDS), object),
      },
      // On touch, the step arrows sit beside a selected token; its controls go to the corners.
      stepArrows: (object) => this.stepArrows?.crossFor(object) ?? 0,
      // Dragged tokens stay put under a ghost and glide to the drop (TokenMotionController).
      onDrag: {
        started: (ids, carried) => this.tokenMotion.dragStarted(ids, carried),
        ended: (cancelled) => this.tokenMotion.dragEnded(cancelled),
      },
      trail: (from, to, radius = 0) => {
        if (from && to) {
          this.rulers.show("trail", { from, to, color: "rgba(255, 255, 255, 0.75)", dashed: true, requireMap: true, gap: radius });
          return;
        }
        this.rulers.remove("trail");
      },
      // Dice and props let go of fast fly on and land; a die is rolled where the user may.
      toss: {
        enabled: () => effectEnabled("toss"),
        cell: (x, y) => battlemapAt(this.store.all().map((object) => object.data), x, y)?.grid.size || MOTION.CELL,
        view: () => this._uncoveredView(),
        // While the connection is down the toss is queued as a plain move: it slides, it does
        // not tumble onto the face it already shows.
        fling: (id, options) => this.propLayer.fling(id, { ...options, roll: options.roll && this._syncStatus !== "closed" && this._syncStatus !== "connecting" }),
        mayRoll: (object) => this.access.mayRollDie(object),
        tossed: (ids) => {
          this._tossed = { ids: new Set(ids), at: performance.now(), shown: new Set() };
        },
      },
    });
    /** Touch devices: arrows around the selected token step it one cell; `suspend()` hides them. */
    this.stepArrows = new StepArrows({
      overlay: this.overlay,
      camera: this.camera,
      store: this.store,
      selection: this.selection,
      sync,
      canEdit: (object) => this.access.mayEdit(object),
      snap: (object, box) => this._snap(object, box),
    });
    this.mapPanel = new MapPanel({
      root,
      viewport: this.viewport,
      overlay: this.overlay,
      camera: this.camera,
      store: this.store,
      selection: this.selection,
      onPatch: (id, patch, final) => {
        this.store.patchLocal(id, patch);
        if (final) this.sync.update(id, patch);
      },
      onFogReset: (id) => this.sync.fogReset(id),
      onRemoveBattlemap: (id) => this.sync.removeBattlemap(id),
    });
    /** The last look given to a note or path, for the next one (`addNote`, the plugin paths' pen). */
    this.looks = new RememberedLooks(() => this.store.table?.id);
    /** The text, look and box each note was last fitted to (`_watchNote`). */
    /** @type {Map<string, string>} */
    this._noteFits = new Map();
    /** The notes to fit in the next frame, each with whether its fit may be written. */
    /** @type {Map<string, boolean>} */
    this._notesToFit = new Map();
    this.actions = new GmActions(this.store, sync, (object, change) => {
      this.looks.remember(lookKind(object), change.data);
      // A label made a paper again gets room for its padding (notes fit in `_watchNote`).
      if (change.data && "style" in change.data && object.kind === "note") this._fitPaper(object.id);
    }, {
      noteLook: (change) => this.access.allowedLook("note", change),
      canArrange: (object) => this.access.mayEdit(object),
      snap: (object, box) => this._snap(object, box),
    });
    this.inspector = new Inspector({
      root,
      store: this.store,
      selection: this.selection,
      actions: this.actions,
      players,
      camera: this.camera,
      onError: (message) => this.hud.notify(message, "error"),
      keepActions: (object) => this.keepActions(object),
      keptOf: (object) => this.keptObjects.get(object.id) ?? null,
      onShowcase: (object) => this.showcaseImage(object),
      mounts: this.mounts,
    });
    this.menu = new ContextMenu(root);
    /** The context menu's entries (opened by `_openMenu`). */
    this.tableMenu = new TableMenu(this);
    /**
     * What the bundled kinds attach (`KindDef.attach`, D21), core-only: the containers their
     * objects lie in by `KindDef.container` (GM info above the tokens), the chrome they lay on the
     * table (`element`; presses there are chrome's while it is `open()`, keys stay in it unless
     * `keysPass(target)`, Delete never deletes from it), and what follows the access.
     * @type {Map<string, HTMLElement>}
     */
    this.containers = new Map();
    /** @type {Set<{element: HTMLElement, open: () => boolean, keysPass?: (target: EventTarget | null) => boolean}>} */
    this.chrome = new Set();
    /** @type {Set<(access: Access) => void>} */
    this.accessFollowers = new Set();
    /**
     * The markers plugin's side of the saved views menu: the markers shown in navigation and
     * flying to one; null without the plugin.
     * @type {{entries: () => import("./SavedViewsMenu.js").MarkerEntry[], go: (id: string) => void} | null}
     */
    this.markerViews = null;
    /** The turn order at the top centre while a combat runs. */
    this.combat = new CombatTracker({
      root,
      store: this.store,
      send: (request) => this.sync.combat(request),
      onChange: () => this._applyTurn(),
    });
    /** A player's call to roll for their tokens that joined the combat. */
    this.initiativePrompt = new InitiativePrompt({ root, tracker: this.combat });
    /** The host's sheets (none for viewers): its four keys and its sheets by provider and kind. */
    this.sheets = sheets ?? null;
    // Plugins with sheets of their own (§7.14): their frames open in the panel too.
    const pluginSheets = !watching && plugins.some((entry) => entry.frames_url && entry.manifest?.sheets?.length);
    /** The character sheet fly-in; missing in the dev harness, which has no sheet pages. */
    this.characterPanel = sheets || pluginSheets
      ? new CharacterPanel({
          root,
          sheets,
          onClose: () => this._syncCharacterButton(),
          onPortrait: (characterId, portrait, ref) =>
            portrait ? this.showPanelPortrait(characterId, portrait, ref) : this.showPrivatePortrait(characterId),
          onNotice: (message) => this.hud.notify(message, "error"),
          protocol: {
            sync: typeof sync.request === "function" && typeof sync.send === "function"
              ? /** @type {import("./sheets/channel.js").SheetSync} */ ({ request: (m, o) => /** @type {any} */ (sync).request(m, o), send: (m) => /** @type {any} */ (sync).send(m), on: (event, handler) => sync.on(event, handler) })
              : null,
            capabilities: () => this.host.capabilities,
            context: () => ({ lang: this.host.i18n?.lang || "en", theme: this.sheetTheme() }),
            // The packs of the system's sheets (§7.14) come from the page's lock.
            plugins: () => plugins,
            isGm: () => this.access.role === "gm",
            creatable: (system) => this.mayCreateDocuments()
              ? (this.host.docs?.creatable ?? []).filter((item) => item.system === system).map((item) => ({ type: item.type, subtype: item.subtype, title: this._docTitle(item) }))
              : [],
            // The token's object shape (§6.5), as the server confirmed it.
            tokenData: (tokenId) => this.store.confirmed.get(tokenId),
            onOpen: (ref) => this.openSheetRef(ref),
            mayAccess: () => this.mayDocAccess(),
            onAccess: (ref, name) => void this.openDocAccess(ref.id, name),
          },
        })
      : null;
    this.hud.setCharacter(!!this.characterPanel && myCharacters.length > 0, false);
    if (this.characterPanel) this._followPanelVitals(this.characterPanel);
    this._syncCharacterLook();
    // The badge's portrait and health follow the character's token on the table.
    if (myCharacters.length) {
      /** @param {TableObject} object */
      const ownToken = (object) => {
        if (object.kind === "token" && this.myCharacters.some((own) => isCharacter(object.data, own.id))) {
          this._syncCharacterLook();
          this._syncMyTokens();
        }
      };
      for (const event of /** @type {const} */ (["added", "changed", "removed"])) this.store.on(event, ownToken);
      this.store.on("state", () => {
        this._syncCharacterLook();
        this._syncMyTokens();
      });
    }
    /** @type {string | null} the own token "Go to my token" went to last, see `goToMyToken` */
    this._myTokenId = null;
    this._syncMyTokens();
    this.tokenPicker = new TokenPicker({
      root,
      viewport: this.viewport,
      camera: this.camera,
      sync,
      tokens: host.tokens,
      onError: (message) => this.hud.notify(message, "error"),
      onShowcase: (source) => this.showcaseSource(source),
      snapDrop: (at) => this._snapDrop(at),
      freeDrop: (at) => freeDrop(this.store.all().map((object) => object.data), at),
      isMaster: () => this.isMaster,
      hints: host.hints,
    });
    this.propPicker = new PropPicker({
      root,
      viewport: this.viewport,
      camera: this.camera,
      sync,
      props: host.props,
      layer: this.propLayer,
      onError: (message) => this.hud.notify(message, "error"),
      hints: host.hints,
    });
    /** The side drawer the pickers open in, and the plugins' drawers (`ui.drawer`). */
    this.drawers = new Drawers({ root, mounts: this.mounts, focusTable: () => this.viewport.focus({ preventScroll: true }) });
    /** The page's "Characters" button beside the way back, for the drawer (`_mountCharacters`). @type {HTMLElement | null} */
    this._charactersButton = null;
    /** The host's libraries the user may use (the GM's; none offline). */
    this.libraries = host.library?.providers || [];
    this.libraryPicker = new LibraryPicker({
      root,
      library: host.library,
      hints: host.hints,
      onError: (message) => this.hud.notify(message, "error"),
      // What an entry adds: all of it selected and in view.
      onAdded: (objects) => {
        if (!objects.length) return;
        for (const object of objects) this.store.upsert(object);
        this.selection.set(objects.map((object) => object.id));
        const minX = Math.min(...objects.map((object) => object.x));
        const minY = Math.min(...objects.map((object) => object.y));
        const maxX = Math.max(...objects.map((object) => object.x + object.width));
        const maxY = Math.max(...objects.map((object) => object.y + object.height));
        this.glideTo({ x: minX, y: minY, width: maxX - minX, height: maxY - minY });
      },
    });
    this.showcase = new Showcase({
      root,
      mayHideAll: () => this.access.mayManage,
      onHideAll: () => this.sync.showcase(null),
    });
    /** @type {(() => void) | null} */
    this._busyToast = null;
    // A file dropped anywhere else on the page than the board or the upload dialog is ignored,
    // never opened by the browser in place of the table.
    guardFileDrops(root.ownerDocument || document);
    this.uploader = new Uploader({
      viewport: this.viewport,
      camera: this.camera,
      files: host.files,
      enabled: () => this.access.mayManage,
      onUploaded: (object, kept) => {
        // Kept with the upload: the inspector shows it as kept from the start.
        if (kept) this._rememberKept(object.id, keptInfo(kept), object.name);
        this.store.upsert(object);
        this.selection.set([object.id]);
      },
      onError: (message) => this.hud.notify(message, "error"),
      onBusy: (busy) => {
        this._busyToast?.();
        this._busyToast = busy ? this.hud.notify(t("upload.busy"), "info", true) : null;
      },
      onPasteText: (text, at) => this._pasteObjects(text, at),
      onNotice: (message) => this.hud.notify(message, "info"),
      onNotHidden: (object) => {
        // Not through `actions`, which marks it as hidden here at once: the mark the message asks
        // the GM to check has to come from the server.
        this.sync.update(object.id, { hidden: true });
        // Longer than other messages: the players may know a secret now.
        const remove = this.hud.notify(t("upload.notHidden", { name: object.name }), "error", true);
        window.setTimeout(remove, NOT_HIDDEN_TOAST_MS);
      },
      // A table whose libraries keep content names every file first, the names they are kept
      // under later; the sandbox and offline tables upload as they always did.
      ask: this.libraries.some((library) => library.keep.length)
        ? async (files, pasted, upload) => {
          // Pictures can be kept in the same step, where a library keeps pictures (SPEC §6.9).
          const outcome = await this.uploadDialog.open(files, { pasted, keep: keepTargets(this.libraries, "image") }, upload);
          // Files while the open dialog's files are on their way (or wait to be tried again).
          if (outcome === "busy") this.hud.notify(t("upload.wait"), "info");
          return outcome;
        }
        : undefined,
    });
    /** The name dialog of uploads (UploadDialog.js) and the name prompt of "Keep as …". */
    this.uploadDialog = new UploadDialog({
      root,
      // Files dropped onto the open dialog join it, as a drop onto the table would.
      onDrop: (files) => this.uploader.uploadFiles(files, this.camera.center()),
    });
    this.keepAsPrompt = new KeepAsPrompt({ root });
    this.replaceDialog = new ReplaceDialog({ root, sizeProblem: (file) => this.uploader.sizeProblem(file) });
    /**
     * What a library kept of the table's objects: what the libraries said when the page was built
     * (`LibraryInfo.kept`, the GM's page config, SPEC §6.9), then what this page learns: a keep, an
     * upload kept with it, a `keep.already` refusal. By object id, its name and link.
     * @type {Map<string, {name: string, url: string | null}>}
     */
    this.keptObjects = keptByLibraries(this.libraries);
    /** The last paste of copied objects, to cascade the next one at the same spot. */
    /** @type {{text: string, at: {x: number, y: number}, count: number} | null} */
    this._lastPaste = null;
    /** When a `die.throttled` refusal was last shown (performance.now()). */
    this._throttledAt = -Infinity;
    /**
     * Who takes a refusal of the server before its toast (`addRefusalHandler`).
     * @type {Set<(refusal: {message: string, id?: string, code?: string}) => boolean>}
     */
    this._refusalHandlers = new Set();
    /** When a `fling.throttled` refusal was last shown. */
    this._flingThrottledAt = -Infinity;
    /**
     * The user's last toss: its objects and the refusals already shown for it, so a refused toss
     * of eight dice says why once, not eight times.
     * @type {{ids: Set<string>, at: number, shown: Set<string>} | null}
     */
    this._tossed = null;
    this.dice = new DiceTray({ root, viewport: this.viewport, camera: this.camera, store: this.store, players });
    // The host has the roll log on every campaign table, for everyone who may open it (viewers
    // too). A master plot's table has none: no panel, but DiceTray still animates.
    this.diceLog = host.rolls
      ? new DiceLog({
          root,
          rolls: host.rolls,
          onChange: (state) => this.hud.setDiceLog(state),
          onDismiss: () => this.hud.diceLog.focus(),
          onEscape: () => this.viewport.focus({ preventScroll: true }),
          // A player's roll as themselves names the player, as the tray's card does.
          playerName: (userId) => this.playerNames.get(userId),
          // The roll field (since 0.12.0), where the host switches it on.
          roller: host.dice?.roller
            ? () =>
                new DiceRoller({
                  dice: /** @type {import("./diceRolls.js").DiceConfig} */ (host.dice),
                  lang: host.i18n?.lang || "en",
                  roll: (request) => this.sendRoll(request),
                  target: () => this.rollTarget(),
                })
            : null,
        })
      : null;
    if (this.diceLog) this.hud.diceLog.setAttribute("aria-controls", this.diceLog.element.id);
    /** The user's dice preferences (settings dialog), when the host has them. */
    this.dicePanel = prefs?.dice
      ? new DicePanel({
          tray: this.dice,
          prefs: prefs.dice,
          userId: () => this.store.me.user_id,
          notify: (message) => this.hud.notify(message, "error"),
        })
      : null;
    /** How the user's own pings look here (the server sends it with them to everyone else). */
    // Kept as stored: a style whose plugin registers later shows once it does (Pings.show).
    this.pingStyle = typeof prefs?.initial?.ping_style === "string" ? prefs.initial.ping_style : "ripple";
    /** The user's token frame (settings dialog), when the host has the preferences. */
    this.looksPanel = prefs
      ? new LooksPanel({
          prefs,
          previewName: myCharacters[0]?.name || "",
          onFrame: (frame) => this._showOwnFrame(frame),
          onPingStyle: (style) => (this.pingStyle = style),
          onColor: (color) => {
            setUserColor(this.store.me.user_id, color);
            this.cursorSection?.recolor();
            this.hud.presence.refresh();
            this._refreshMarkers();
          },
          // The user's own moves show the new trail before the server's `looks` confirms it.
          onTrailStyle: (style) => setUserTrail(this.store.me.user_id, style),
          foreignGmFrame: () => this.access.isGm && tokenLooks.gmId !== null && tokenLooks.gmId !== this.store.me.user_id,
          userId: () => this.store.me.user_id,
          notify: (message) => this.hud.notify(message, "error"),
        })
      : null;
    /** The Appearance tab's cursor section: share the own pointer or not (on this device). */
    /** @type {CursorSection | null} */
    this.cursorSection = null;
    if (this.looksPanel) {
      this.cursorSection = new CursorSection({
        looks: this.looksPanel,
        userId: () => this.store.me.user_id,
        onShare: (share) => share || this.cursorShare.stop(),
      });
    }
    this.settings = new SettingsDialog({
      root,
      button: this.hud.settings,
      sync,
      dicePanel: this.dicePanel,
      looksPanel: this.looksPanel,
      files: host.files,
      manageUrl: host.manage?.url ?? "",
      notify: (message) => this.hud.notify(message, "error"),
      isMaster: () => this.store.isMaster,
      mounts: this.mounts,
    });
    this.addMenu = new AddMenu(root, this.hud.add, [], {
      onFiles: (files) => this.uploader.uploadFiles(files, this.camera.center()),
    });
    this._mountCore();
    this._mountModals();
    this._mountMenus();
    this._mountDrawers();
    this._mountTools();

    this._spaceHeld = false;
    /** Codes of the keys held for a keyboard pan (`_setPanKey`). @type {Set<string>} */
    this._panKeysHeld = new Set();
    this._keyPanFast = false;
    /** Held presses, taps, double-taps and finger pans (its press ring sits in the overlay). */
    this.taps = new TouchTaps(this);
    /**
     * The last left press on the table, so the second press of its double-click still counts
     * there when chrome (the Inspector) opened under the pointer in between (`_bindInput`).
     * @type {PressGuard<{objectId: string | null, target: Element}>}
     */
    this.pressGuard = new PressGuard();

    this._bindStore();
    // Before the table's own pointerdown (`_bindInput`): a second finger becomes a pinch, nothing else.
    this.touch = new TouchGestures({
      viewport: this.viewport,
      root,
      camera: this.camera,
      onStart: () => this._onPinchStart(),
      onEnd: () => this.stepArrows.suspend(false),
    });
    this._bindInput();
    this.camera.on("change", (camera) => this.hud.setZoom(camera.scale));
    this.hud.setZoom(this.camera.scale);
    sync.on("status", (status) => this._onSyncStatus(status));
    sync.on("message", (message) => {
      if (this._onLiveMessage(message)) return;
      // The sync answers its own paste and create requests, and its heartbeats.
      if (message.type === "object.duplicated" || message.type === "object.created" || message.type === "object.converted" ||
        message.type === "presence.pong") return;
      if (message.type === "presence") {
        this.hud.presence.set(message.people);
        return;
      }
      // Documents are the sheets' and the access dialog's (sheets/channel.js, sync.request).
      if (message.type.startsWith("doc.")) return;
      // Namespaced messages are the plugins' (`ctx.messages`), their answers the sync's.
      if (message.type.startsWith("x.") || message.type === "message.done") return;
      // The showcase and dice rolls are no table objects: they bypass the store.
      if (message.type === "showcase") {
        this.showcase.set(message.showcase);
        return;
      }
      if (message.type === "dice.rolled") {
        this._onDiceRolled(message);
        return;
      }
      if (message.type === "combat") {
        this.combat.set(message.combat);
        return;
      }
      // Only the user's own views, to all of the user's tabs.
      if (message.type === "saved_views.updated") {
        this._showSavedViews(message.saved_views);
        return;
      }
      if (message.type === "looks") {
        setUserColors(message.looks?.colors);
        setUserTrails(message.looks?.trails);
        tokenLooks.set(message.looks);
        this.hud.presence.refresh();
        this._refreshMarkers();
        return;
      }
      // The server rolls no initiative for this game (no token named) or for one token: the
      // tracker asks for the result instead.
      if (message.type === "error" && message.code === ERROR.combatManual) {
        this.combat.manualNeeded(typeof message.id === "string" ? message.id : null);
        return;
      }
      // Prop definitions first, so the prop objects of the state find theirs.
      if (message.type === "state") {
        takeCapabilities(this.host, message.capabilities);
        this.tokenMotion.clear();
        propLibrary.set(message.props);
        setUserColors(message.looks?.colors);
        setUserTrails(message.looks?.trails);
        tokenLooks.set(message.looks);
      }
      this.tokenMotion.applyServerMessage(message);
      if (message.type === "state") {
        this.showcase.set(message.showcase || null);
        this.combat.set(message.combat || null);
        this.hud.presence.set(message.presence, message.me.presence_key);
        this._showSavedViews(message.saved_views);
      }
    });
    /** Whether the user was told that changes wait for the connection (once per outage). */
    this._queuedNotice = false;
    sync.on("queued", () => {
      if (this._queuedNotice) return;
      this._queuedNotice = true;
      this.hud.notify(t("status.queued"));
    });
    // Token frames follow the users' choices; their motion stops with "reduce effects" or the
    // Performance tab's switch (CSS, by the root's classes).
    tokenLooks.on("change", () => this._refreshFrames());
    // A token overlay's plugin that registers after the state (or stops) redraws the tokens, once
    // per batch of registrations.
    TOKEN_OVERLAYS.on("change", perBatch(() => this._refreshFrames()));
    // An image frame's plugin that registers after the state (or stops) redraws its frames, once
    // per batch of registrations.
    IMAGE_FRAMES.on("change", perBatch(() => this._refreshImageFrames()));
    applyEffectClasses(document.body);
    let pathMotions = effectEnabled("path-motions");
    const reduceEffects = () => {
      root.classList.toggle("is-effects-reduced", effectsReduced());
      // Path motions are chosen when a path renders (pathMotions.activeMotion).
      const motions = effectEnabled("path-motions");
      if (motions === pathMotions) return;
      pathMotions = motions;
      for (const object of this.store.all()) if (object.kind === PATH_KIND) object.renderContent();
    };
    reduceEffects();
    // A plugin's path styles, motions or markers coming or going change how paths draw: once
    // per batch of registrations.
    const redrawPaths = perBatch(() => {
      for (const object of this.store.all()) if (object.kind === PATH_KIND) object.renderContent();
    });
    for (const name of ["pathStyles", "pathMotions", "pathMarkers"]) registries.registry(name).on("change", redrawPaths);
    window.addEventListener(EFFECTS_EVENT, reduceEffects);
    window.addEventListener("storage", reduceEffects);
    onMotionReducedChange(reduceEffects);
    soundGate.install();
    soundGate.on("change", (blocked) => this.hud.setSoundHint(blocked));
    // A state applies the access itself, once, when everything it brought is in place.
    this.access.on("change", () => { if (!this.store.applyingState) this._applyAccess(); });
    this._attachKinds();
  }

  /**
   * Attach the kinds that bring table parts of their own (`KindDef.attach`, core-only, D21): a
   * bundled kind plugin builds its layer, card, tools and menus with the Table itself, here
   * and whenever such a kind is registered later (the plugins load after the Table is made, before
   * `start`). When the kind goes, what its `attach` returned takes them down; `_detachKinds`
   * takes every kind down and lets go of the registry (a test's table, a later teardown). The
   * kind's objects are made again either way (`ObjectStore.remake`), so a kind whose plugin
   * stopped leaves fallback objects on its layer, not nothing. A
   * plugin's `attach` runs through its guard (`plugins/context.js`): a throw there is its
   * `plugin.error`.
   */
  _attachKinds() {
    /** @type {Map<string, {def: object, detach: (() => void) | null}>} */
    const attached = new Map();
    const objectKinds = registries.registry("objectKinds");
    const attach = (/** @type {string} */ id) => {
      const kind = kindDef(id);
      if (!kind.attach || attached.has(id)) return;
      let detach = null;
      try {
        const result = kind.attach.call(kind.def, this);
        if (typeof result === "function") detach = result;
      } catch (error) {
        console.error(`[table] object kind ${id}: attach failed`, error);
      }
      attached.set(id, { def: kind.def, detach });
    };
    const detach = (/** @type {string} */ id) => {
      const entry = attached.get(id);
      if (!entry) return;
      attached.delete(id);
      try {
        entry.detach?.();
      } catch (error) {
        console.error(`[table] object kind ${id}: detach failed`, error);
      }
    };
    for (const id of objectKinds.ids()) attach(id);
    const off = objectKinds.on("change", (/** @type {{type: string, id: string}} */ { type, id }) => {
      if (type === "added") attach(id);
      else detach(id);
      // The kind's objects follow it: fallback objects once it went, its own once it came.
      this.store.remake(id);
    });
    this._detachKinds = () => {
      off();
      for (const id of [...attached.keys()]) detach(id);
    };
  }

  /**
   * Open the connection already, while the plugins still load (SPEC §7.4): the handshake and the
   * server's state come in meanwhile, and the table acts on them only at `start()`, in order, so
   * no plugin misses a message it would see if the socket opened then. Only a socket can be held
   * like this (`SyncClient`); without access nothing opens.
   */
  connectEarly() {
    if (this.access.role === "denied" || !this.sync.release) return;
    this.sync.connect({ held: true });
  }

  /** Open the connection, or act on the one `connectEarly` opened; the server answers with the full state. */
  start() {
    if (this.access.role === "denied") {
      this.denyAccess();
      return;
    }
    this.skin.settle();
    this._applyAccess();
    if (this.sync.held) this.sync.release?.();
    else this.sync.connect();
    this.viewport.focus({ preventScroll: true });
  }

  /**
   * The connection's status changed.
   * @param {import("./types.js").SyncStatus} status
   */
  _onSyncStatus(status) {
    this.hud.setStatus(status);
    this._online = status === "open";
    this._syncStatus = status;
    // Without a socket no latency is measured: the presence list shows none.
    this.hud.presence.local = status === "offline";
    // Who is still there comes back with their next move, and with the next state.
    if (!this._online) {
      this.tokenMotion.clear();
      this.ghostCursors.clear();
      this.cursorShare.shown = false;
      this.hud.presence.set(null);
    }
    if (status === "open") this._queuedNotice = false;
    if (status === "denied") this.denyAccess();
    // A server of another protocol version takes nothing from this page: read-only until the
    // page has reloaded (`ProtocolReload`), so nothing is made that could never be saved.
    if (status === "outdated") this.access.setOutdated();
  }

  /** The user may not see this table (any more): the access dialog, and nothing else works. */
  denyAccess() {
    // Denied from the start, nothing changes for the access object: its gates close here.
    if (this.access.role === "denied") this._applyAccess();
    else this.access.deny();
    this.tokenMotion.destroy();
    this.hud.setStatus("denied");
    this.root.classList.add("is-denied");
    if (!this.accessDialog) this.accessDialog = new AccessDialog(this.root, this._dialogLinks);
    this.accessDialog.open();
  }

  /**
   * Put what `access` says on the table: the HUD, the tools, the panels and every object. It runs
   * on every `change` of it and with every state, in both directions: a table that was read-only
   * gets its tools back without a reload.
   */
  _applyAccess() {
    const access = this.access;
    const readOnly = access.readOnly;
    const manages = access.mayManage;
    this.root.classList.toggle("is-read-only", readOnly);
    for (const object of this.store.all()) this._applyPermissions(object);
    // The pickers' drawers close on their own (their gate); the library picker is a dialog.
    if (!manages && this.libraryPicker.isOpen) this.libraryPicker.close();
    // Whatever was under way ends on a read-only table: nothing lands once the table is closed to
    // the user (the tools with `readOnlyCancel`: a drag, the marquee, the pen, the ruler, fitting
    // the grid).
    this.tools.applyAccess(access);
    if (readOnly) {
      this.selection.clear();
      if (this.characterPanel?.isOpen) this.characterPanel.close();
      this.cursorShare.stop();
    }
    // After the drag was cancelled: its way back still goes out to everyone else.
    this.sync.setReadOnly?.(readOnly);
    this._showSelectionMode();
    // The mounted chrome follows on its own: the "Add" menu, the HUD's buttons, the settings
    // tabs, the drawers, the inspector, and the context menu closes on a read-only table.
    this.mounts.applyAccess(access);
    for (const follow of this.accessFollowers) follow(access);
    this.savedViewsMenu.setEnabled(access.hasViews);
    this._showSavedViews(this.savedViews);
    this.mapPanel.update();
    this.transformer.scheduleUpdate();
    this.showcase.applyAccess();
    this.combat.refresh();
    this.initiativePrompt.update();
  }

  /**
   * Whether the user may open this token's character, foe or companion panel: `access` says whose
   * sheets they may open, the panel which kinds it has. The server checks again.
   * @param {TableObject | null | undefined} object
   * @returns {object is TableObject}
   */
  canOpenCharacter(object) {
    return !!this.characterPanel && !!object && this.access.mayOpenSheet(object) && this.sheetTargetOf(object) !== null;
  }

  /**
   * The sheet this token's source opens (`sheetTarget`): by its provider and kind, the host's
   * first, then the plugins', then the host's four keys.
   * @param {TableObject} object
   */
  sheetTargetOf(object) {
    return sheetTarget(sourceOf(object.data), object.id, this.sheets);
  }

  /** @param {TableObject} object  a token with a sheet */
  openCharacter(object) {
    const panel = this.characterPanel;
    const target = panel && this.canOpenCharacter(object) ? this.sheetTargetOf(object) : null;
    if (!panel || !target) return;
    const name = object.data.name;
    const ref = target.ref;
    if (target.alias === "vehicle") panel.openVehicle(object.id, name, ref);
    else if (target.alias === "pet") panel.openPet(object.id, ref.id, name, ref);
    else if (target.alias === "character") panel.open(ref.id, this._characterName(ref.id) || name, ref);
    else if (target.alias === "foe") panel.openFoe(object.id, name, ref);
    else panel.openSheet(target, name);
    this._syncCharacterButton();
  }

  /**
   * A sheet asked to open another (`open`, §7.14): a document embedded in its own, by its source.
   * Also a document from the "Characters" drawer or a new one. The title is a token's name of it,
   * else `name`.
   * @param {import("./types.js").SourceRef} ref
   * @param {string} [name]  the document's name
   */
  openSheetRef(ref, name = "") {
    const target = sheetTarget(ref, null, this.sheets);
    if (!target || target.alias || !this.characterPanel) return;
    const token = this.store.all().find((object) => object.kind === "token" && sameSource(sourceOf(object.data), ref));
    this.characterPanel.openSheet(target, token?.data.name || name);
    this._syncCharacterButton();
  }

  /** The theme a sheet's page gets (`hello.theme`, `theme`): the page's skin and its tokens. */
  sheetTheme() {
    const applied = this.skin?.applied;
    /** @type {Record<string, string>} */
    const tokens = {};
    for (const [name, value] of Object.entries(applied?.tokens ?? {})) {
      if (/^--table-[a-z0-9-]+$/.test(name) && typeof value === "string") tokens[name] = value;
    }
    return { skin: applied ? this.skin.id : "", tokens };
  }

  /**
   * Whether the GM's access dialog of documents is offered (SPEC §5.5): only to the GM, only on
   * a table with the capability docs and a host that names the route.
   */
  mayDocAccess() {
    return this.access.mayManage && !this.access.readOnly && this.host.capabilities.has("docs") && !!this.host.docs?.access && typeof this.sync.request === "function";
  }

  /**
   * Open the access dialog of a document; its module loads with the first one.
   * @param {string} id
   * @param {string} name
   */
  async openDocAccess(id, name) {
    const access = this.host.docs?.access;
    if (!this.mayDocAccess() || !access) return;
    const { DocAccessDialog } = await import("./sheets/DocAccessDialog.js");
    this.docAccessDialog ??= new DocAccessDialog({
      root: this.root,
      docs: { access },
      request: (message) => /** @type {any} */ (this.sync).request(message),
      notify: (message) => this.hud.notify(message, "error"),
    });
    this.docAccessDialog.open(id, name);
  }

  /** Whether the private viewer may show this token's portrait: a character, foe or pet token
   * the user sees.
   * @param {TableObject} object
   */
  _portraitAllowed(object) {
    const kind = sourceKind(object.data);
    const linked = kind !== null && (CHARACTER_KINDS.has(kind) || FOE_KINDS.has(kind) || kind === SOURCE_KINDS.pet);
    return object.kind === "token" && linked && this.access.sees(object);
  }

  /** Show an already visible character, foe or pet image locally, without a showcase socket
   * message. The user's own characters bring their whole portrait in the page config; another
   * token's whole image is fetched for a token the user sees (`host.tokens.portrait`), else its
   * token image is shown.
   * @param {string | number | null} characterId  null for a foe or pet token
   * @param {TableObject} [token]  the character's token, when known; a foe or pet token always
   */
  async showPrivatePortrait(characterId, token) {
    const own = characterId == null ? undefined : this.myCharacters.find((character) => String(character.id) === String(characterId));
    if (!token && characterId != null) {
      token = this.store.all().find((object) => isCharacter(object.data, characterId) && this._portraitAllowed(object));
    }
    if (!own && !token) return;
    // Only the latest request opens: a slower earlier answer would show the wrong portrait.
    const request = (this._portraitRequest = (this._portraitRequest || 0) + 1);
    let image = own?.full_image_url || null;
    if (!own && token && this.host.tokens) {
      try {
        image = await this.host.tokens.portrait(token.id);
      } catch (error) {
        console.warn("table: portrait", error);
      }
      if (request !== this._portraitRequest) return;
      // Hidden or removed meanwhile: the portrait is no longer the user's to see.
      const current = this.store.get(token.id);
      if (!current || !this._portraitAllowed(current)) return;
      token = current;
    }
    this.showcase.openPrivate({
      name: token?.data.name || own?.name || "",
      image_url: image || token?.data.url || own?.image_url || null,
    });
  }

  /**
   * The portrait the character panel shows, large and only here; the GM can show it to everyone
   * with the table's showcase (`showcaseSource`, checked by the server again): the source of the
   * character's token on the table.
   * @param {string | number} characterId
   * @param {{name: string, image_url: string | null}} portrait
   * @param {import("./types.js").SourceRef} [ref]  the sheet's source (a page of the protocol):
   *   its token, not a character's of the same id
   */
  showPanelPortrait(characterId, portrait, ref) {
    const token = this.access.mayManage
      ? this.store.all().find((object) => object.kind === "token" && (ref ? sameSource(sourceOf(object.data), ref) : isCharacter(object.data, characterId)))
      : undefined;
    const source = sourceOf(token?.data);
    const share = source ? () => this.showcaseSource(source) : null;
    this.showcase.openPrivate(portrait, share);
  }

  /**
   * A character's name from its own token or the user's characters (a pet's token knows only
   * its owner's id).
   * @param {string | number} characterId
   */
  _characterName(characterId) {
    const token = this.store.all().find((object) => object.kind === "token" && isCharacter(object.data, characterId));
    return token?.data.name || this.myCharacters.find((character) => String(character.id) === String(characterId))?.name || "";
  }

  /**
   * A foe, pet or character panel follows its token: when the server confirms another health or
   * protection for it (`data.health`, `data.protection_used`: a second tab, the pet's owner or GM,
   * the companion's sheet, a reconnect), the panel's page reloads its health card. A character's
   * page follows each of its tokens. Local edits not yet confirmed don't count, so the card never
   * shows a value the server may still refuse.
   * @param {CharacterPanel} panel
   */
  _followPanelVitals(panel) {
    /** What each foe, pet or character token's panel last showed, by token id. @type {Map<string, string>} */
    const seen = new Map();
    /** @param {TableObject} object */
    const vitals = (object) => {
      if (vitalsPage(object) === null) return null;
      const data = this.store.confirmed.get(object.id)?.data;
      return JSON.stringify([data?.health ?? null, data?.protection_used ?? null]);
    };
    /** @param {TableObject} object */
    const note = (object) => {
      // A page opened for the token follows its data (§7.14).
      if (object.kind === "token") panel.followToken(object.id, this.store.confirmed.get(object.id) ?? null);
      const now = vitals(object);
      if (now === null) return;
      const before = seen.get(object.id);
      seen.set(object.id, now);
      const page = vitalsPage(object);
      if (before !== undefined && before !== now && page !== null) panel.refreshPage(page);
    };
    this.store.on("added", note);
    this.store.on("changed", note);
    this.store.on("removed", (object) => seen.delete(object.id));
  }

  /** The HUD's "my character" button: open the first own character, or close the panel. */
  toggleMyCharacter() {
    const panel = this.characterPanel;
    const [character] = this.myCharacters;
    if (!panel || !character) return;
    if (panel.isOpen && this.myCharacters.some((own) => String(own.id) === panel.characterId)) {
      panel.close();
      return;
    }
    const token = this.store.all().find((object) => object.kind === "token" && isCharacter(object.data, character.id));
    panel.open(character.id, character.name, sourceOf(token?.data) ?? undefined);
    this._syncCharacterButton();
  }

  /** The "my character" badge's name, portrait and health: from the character's token if it is on the table. */
  _syncCharacterLook() {
    const [character] = this.myCharacters;
    if (!character) return;
    const token = this.store.all().find((object) => object.kind === "token" && isCharacter(object.data, character.id));
    this.hud.setCharacterLook({
      name: character.name,
      image: token?.data.url || character.image_url || null,
      health: token ? readHealth(token.data.data) : null,
    });
  }

  /** The user's own character tokens they see on the table (`ownTokens`). */
  _myTokens() {
    return ownTokens(this.store.all(), this.myCharacters.map((character) => character.id));
  }

  _syncMyTokens() {
    this.hud.setMyTokens(this._myTokens().length);
  }

  /**
   * The badge's "Go to my token": glide to the next of the user's own tokens (the first, then
   * the others in turn), keeping the zoom unless the token would be too small to make out, and
   * select it when the user may move it. Without a token it says so.
   */
  goToMyToken() {
    const token = nextToken(this._myTokens(), this._myTokenId);
    if (!token) {
      this.hud.notify(t("character.goToTokenNone"));
      return;
    }
    this._myTokenId = token.id;
    const { x, y, width, height } = token.data;
    this.glideTo({ x, y, width, height }, MY_TOKEN_MIN_PX / Math.max(width, height, 1));
    if (this.access.mayEdit(token)) this.selection.set([token.id]);
  }

  _syncCharacterButton() {
    const panel = this.characterPanel;
    const ownOpen = !!panel?.isOpen && this.myCharacters.some((own) => String(own.id) === panel.characterId);
    this.hud.setCharacter(!!panel && this.myCharacters.length > 0, ownOpen);
  }

  /**
   * Send a roll of the dice log's roll field (socket `roll`, SPEC §6.6): null when it went
   * through, else the refusal's words (the server's, or that it got no answer). An offline table
   * rolls in the browser.
   * @param {import("./DiceRoller.js").RollRequest} request
   * @returns {Promise<string | null>}
   */
  async sendRoll(request) {
    const sync = /** @type {any} */ (this.sync);
    if (typeof sync.request === "function") {
      try {
        const answer = await sync.request({ type: "roll", ...request });
        return answer?.type === "error" ? String(answer.message || t("diceRoller.noAnswer")) : null;
      } catch {
        return t("diceRoller.noAnswer");
      }
    }
    if (typeof sync.roll === "function") {
      sync.roll(request);
      return null;
    }
    return t("diceRoller.noAnswer");
  }

  /**
   * Whom the roll field rolls for: the one selected token, when it has a source the user may roll
   * for (the GM any, a player their own, as `roll` checks), with its name; else nobody, and the
   * roll is the user's own.
   * @returns {import("./DiceRoller.js").RollTarget | null}
   */
  rollTarget() {
    if (this.selection.size !== 1) return null;
    const [id] = this.selection.ids;
    const object = this.store.get(id);
    if (!object || !this.access.mayOpenSheet(object)) return null;
    const source = sourceOf(object.data);
    if (!source) return null;
    // Only the reference's three parts: the socket takes nothing else.
    return { name: object.data.name || t("diceLog.roll"), actor: sourceRef(source.provider, source.kind, source.id), token: object.id };
  }

  /**
   * Zoom and pan so that every object is visible. On a phone, where that can be tiny, the camera
   * stays at a zoom that shows the objects and centres on the tokens (`fitView`).
   */
  fitAll() {
    const objects = this.store.all();
    if (!objects.length) {
      this.camera.fitTo({ x: -400, y: -300, width: 800, height: 600 });
      return;
    }
    const all = boundsOf(objects);
    const tokens = objects.filter((object) => object.kind === "token");
    const focus = tokens.length ? boundsOf(tokens) : null;
    this.camera.fitTo(all, focus ? { x: focus.x + focus.width / 2, y: focus.y + focus.height / 2 } : undefined);
  }

  /**
   * Show the table's start view: its world point in the middle of the viewport at its zoom,
   * whatever the viewport's size.
   * @param {number} [duration]  of the flight in ms; 0 jumps
   */
  goToStartView(duration) {
    if (this.startView) this.goToView(this.startView, duration);
  }

  /**
   * Show a view (the start view or a saved one): its world point in the middle of the viewport
   * at its zoom.
   * @param {import("./types.js").StartView} view
   * @param {number} [duration]  of the flight in ms; 0 jumps
   */
  goToView(view, duration) {
    const rect = this.camera.rect;
    if (!rect.width || !rect.height) return;
    const width = rect.width / view.scale;
    const height = rect.height / view.scale;
    this.camera.flyTo({ x: view.x - width / 2, y: view.y - height / 2, width, height }, duration);
  }

  /** The current view as the server stores it (x/y to 0.01, the scale to 0.0001). */
  currentView() {
    const { x, y } = this.camera.center();
    return { x: round2(x), y: round2(y), scale: Math.round(this.camera.scale * 1e4) / 1e4 };
  }

  /**
   * Take the current view as one of the user's saved views, like a photo.
   * @param {string} name
   */
  saveView(name) {
    if (!this.access.maySaveViews) return;
    this._setSavedViews([...this.savedViews, { id: newViewId(this.savedViews), name, ...this.currentView() }]);
    this.hud.flashViews();
    this.hud.notify(t("views.saved", { name }));
  }

  /**
   * GM: make a view the table's start view (where everyone opens the table), or clear it.
   * @param {import("./types.js").StartView | null} view
   */
  setStartView(view) {
    if (!this.access.mayManage) return;
    this.sync.updateTable({ settings: { start_view: view && { x: view.x, y: view.y, scale: view.scale } } });
    if (view) this.hud.notify(t("startView.saved"));
  }

  /**
   * Replace the user's saved views; shown at once, the server answers with `saved_views.updated`.
   * @param {import("./types.js").SavedView[]} views
   */
  _setSavedViews(views) {
    if (!this.access.maySaveViews) return;
    this._showSavedViews(views);
    this.sync.setSavedViews(views);
  }

  /** @param {import("./types.js").SavedView[] | undefined} views */
  _showSavedViews(views) {
    this.savedViews = Array.isArray(views) ? views : [];
    this.savedViewsMenu.setState({
      views: this.savedViews,
      startView: this.startView,
      canSetStart: this.access.mayManage,
      canSave: this.access.maySaveViews,
    });
  }

  /**
   * Ping a world position: shown here at once, and to everyone else through the server. Over the
   * server's limit (3 per 2 s) nothing happens, as the server would drop it. With `pull` (the GM
   * held Shift) the players' view also flies there (`pullPlayers`); for anyone else, and on a
   * master table, it is just a ping.
   * @param {{x: number, y: number}} at
   * @param {{pull?: boolean}} [options]
   */
  ping(at, { pull = false } = {}) {
    if (!this.access.mayPing || !this.pings?.take()) return;
    this.pings.show({ ...at, name: t("ping.you"), userId: this.store.me.user_id, style: this.pingStyle });
    const spot = { x: Math.round(at.x), y: Math.round(at.y) };
    this.sync.ping(spot.x, spot.y);
    if (pull) this.pullPlayers(spot);
  }

  /**
   * Take the server's refusals before their toast: `handler` returns true for one it handled
   * itself, which shows nothing then (the plugin dice sends a throttled die's again).
   * @param {(refusal: {message: string, id?: string, code?: string}) => boolean} handler
   * @returns {() => void}  removes it
   */
  addRefusalHandler(handler) {
    this._refusalHandlers.add(handler);
    return () => this._refusalHandlers.delete(handler);
  }

  /**
   * GM: move every player's camera to a view of the GM's current size centred on a world point.
   * A master table has no players: the server would refuse it.
   * @param {{x: number, y: number}} at
   */
  pullPlayers(at) {
    if (!this.access.mayManage || this.isMaster) return;
    const { width, height } = this._glideTarget || this.camera.viewRect();
    const center = { x: round2(at.x), y: round2(at.y) };
    const sent = this.sync.pullView(
      {
        x: round2(at.x - width / 2),
        y: round2(at.y - height / 2),
        width: round2(width),
        height: round2(height),
      },
      center,
    );
    // Offline and in the sandbox no pull goes out, so nobody's view moves.
    if (sent) this.hud.notify(t("pull.done"));
  }

  /**
   * Pings and view pulls pass the store by; they change no object.
   * @param {import("./types.js").ServerMessage} message
   * @returns {boolean} whether the message was handled here
   */
  _onLiveMessage(message) {
    if (message.type === "ping") {
      const name = message.gm
        ? t("ping.gm", { name: message.name })
        : this.playerNames.get(message.by) || message.name;
      this.pings?.show({ x: message.x, y: message.y, name, userId: message.by, style: message.style });
      return true;
    }
    if (message.type === "ruler") {
      const key = `user-${message.by}`;
      if (message.clear || !message.from || !message.to) {
        this.rulers.fade(key);
        return true;
      }
      const name = message.gm ? t("ping.gm", { name: message.name }) : this.playerNames.get(message.by) || message.name;
      this.rulers.show(key, { from: message.from, to: message.to, color: userColor(message.by), name });
      return true;
    }
    if (message.type === "cursor") {
      if (message.by === this.store.me.user_id) return true;
      const name = message.gm ? t("ping.gm", { name: message.name }) : this.playerNames.get(message.by) || message.name;
      this.ghostCursors.update({ by: message.by, x: message.x, y: message.y, name, style: message.style, color: userColor(message.by) });
      return true;
    }
    if (message.type === "cursor.leave") {
      this.ghostCursors.leave(message.by);
      return true;
    }
    if (message.type === "view.pull") {
      // The server sends pulls to players only; the GM's own view stays.
      if (!this.access.isGm) this.camera.flyTo(message.rect);
      return true;
    }
    if (message.type === "tokens.gathered") {
      this.hud.notify(t("gather.done", { moved: message.moved, locked: message.locked }), "info");
      return true;
    }
    return false;
  }

  /**
   * Show a character's, NPC's, pet's or foe's whole image to everyone (GM only).
   * @param {import("./types.js").SourceRef} source
   */
  showcaseSource(source) {
    if (!this.access.mayManage) return;
    this.sync.showcase(source);
  }

  /**
   * Show an image object to everyone (GM only; the server refuses one players don't see).
   * @param {TableObject} object
   */
  showcaseImage(object) {
    if (!this.access.mayManage) return;
    this.sync.showcase({ object: object.id });
  }

  /**
   * Convert notes to GM info or GM info to notes (GM; the core message `object.convert`, offered
   * with the `gminfo` capability): they keep their ids and come back with
   * their new kind (`ObjectStore.upsert` replaces them), and stay selected. A selection of more
   * than the server's `MAX_CONVERT` goes in batches, one after the other. The server refuses a
   * whole batch when one of it can't be converted; its error shows as a toast and the batches
   * after it are not sent. The kind that asked tells the GM what came of it (`gminfo`).
   * @param {string[]} ids
   * @param {"gminfo:gminfo" | "note"} to
   * @returns {Promise<string[]>}  the converted ids
   */
  async convertObjects(ids, to) {
    if (!this.access.mayManage || !ids.length) return [];
    /** @type {string[]} */
    const done = [];
    try {
      for (let start = 0; start < ids.length; start += MAX_CONVERT) {
        const batch = await this.sync.convert(ids.slice(start, start + MAX_CONVERT), to);
        if (!batch.length) break;
        done.push(...batch);
      }
      if (done.length) this.selection.set(done.filter((id) => this.store.get(id)));
    } catch (error) {
      this.hud.notify(error instanceof Error ? error.message : String(error), "error");
    }
    return done;
  }

  /** Delete the selected objects the local user may delete (`Access.mayCopyOrDelete`). */
  deleteSelection() {
    for (const id of [...this.selection.ids]) {
      const object = this.store.get(id);
      if (!object || !this.access.mayCopyOrDelete(object)) continue;
      this.sync.delete(id);
      this.selection.remove(id);
    }
  }

  _bindStore() {
    const store = this.store;
    // An open saved views popup lists the markers.
    for (const event of /** @type {const} */ (["added", "changed", "removed"])) {
      store.on(event, (object) => { if (object.kind === MARKER_KIND) this.savedViewsMenu.refreshMarkers(); });
    }
    store.on("state", () => this.savedViewsMenu.refreshMarkers());
    store.on("added", (object) => {
      this._place(object);
      this.tokenMotion.added(object);
      this._applyPermissions(object);
      if (object instanceof TokenObject) object.setTurn(object.id === this.combat.activeToken);
      this.combat.refresh();
    });
    store.on("changed", (object) => {
      this._place(object);
      this._applyPermissions(object);
      if (object.kind === "token") this.combat.refresh();
    });
    // Notes fit their text whenever it changes, whoever changed it.
    store.on("added", (object) => this._watchNote(object));
    store.on("changed", (object) => this._watchNote(object));
    store.on("removed", (object) => {
      this._noteFits.delete(object.id);
      this.tokenMotion.removed(object);
      this.selection.remove(object.id);
      this.combat.refresh();
    });
    store.on("moved", (object) => {
      this.tokenMotion.moved(object);
    });
    store.on("state", ({ table, first }) => {
      // The state confirms the page's lock of a master table (or sets it, should the page not have).
      if (first) this.masterLock.begin(store.isMaster);
      this._syncDiceLog(store.isMaster);
      this._applyTable(table);
      this._applyAccess();
      if (first) {
        if (this.startView) this.goToStartView(0);
        else this.fitAll();
      }
    });
    store.on("table", (table) => this._applyTable(table));
    store.on("error", ({ message, id, code }) => {
      // Usually a race (someone deleted or hid the object a moment ago): the store dropped its
      // stale copy, and there is nothing to tell.
      if (code === ERROR.objectUnknown) return;
      // The combat ended or has not started: the tracker shows what the server last sent.
      if (code === ERROR.combatInactive) {
        this.combat.refresh();
        return;
      }
      // A part that takes the refusal itself (the plugin dice sends a die's again).
      for (const handler of this._refusalHandlers) {
        try {
          if (handler({ message, id, code }) === true) return;
        } catch (error) {
          console.error("[table] a refusal handler failed", error);
        }
      }
      // The dice are paced under the server's limit; should a refusal still come (another tab of
      // the user's), one toast says it, not one per die.
      if (code === "die.throttled") {
        const now = performance.now();
        if (now - this._throttledAt < THROTTLE_TOAST_MS) return;
        this._throttledAt = now;
      }
      if (code === "fling.throttled") {
        const now = performance.now();
        if (now - this._flingThrottledAt < THROTTLE_TOAST_MS) return;
        this._flingThrottledAt = now;
      } else if (id && this._tossed?.ids.has(id) && performance.now() - this._tossed.at < THROTTLE_TOAST_MS) {
        if (this._tossed.shown.has(message)) return;
        this._tossed.shown.add(message);
      }
      this.hud.notify(message, "error");
    });
    this.selection.on("change", (ids) => {
      for (const object of store.all()) {
        object.element.classList.toggle("is-selected", ids.includes(object.id));
      }
      this.diceLog?.refreshTarget();
    });
    // The plugins' hooks (SPEC §7.10.2): never from "moved" or during a drag (P-1, P-7).
    bindTableHooks(hooks, { store, selection: this.selection, camera: this.camera });
  }

  /**
   * The dice log on each socket state (a reconnect fills its gap), not on every table change: a
   * master plot's table has none.
   * @param {boolean} master  `store.isMaster`
   */
  _syncDiceLog(master) {
    this.diceLog?.setEnabled(!master);
  }

  /**
   * Show the table's settings: cloth, and the settings dialog's fields (the name is the page title).
   * @param {import("./types.js").TableInfo} table
   */
  _applyTable(table) {
    const settings = table.settings;
    this.cloth.apply(settings);
    this.clothPattern.apply(settings);
    this.effects.apply(settings.effect);
    // The GM's switch: off hides everyone's cursors and stops sending the own one.
    this.cursorsOn = settings.cursors !== false;
    this.ghostCursors.setEnabled(this.cursorsOn);
    if (!this.cursorsOn) this.cursorShare.stop();
    this.settings.setTable(table);
    // What players may create and change follows the GM's settings through `access`, whose
    // `change` the store's update of the permissions has emitted already (`_applyAccess`).
    // Saving a new start view never moves anyone's camera; "pull players" does that.
    this.startView = settings.start_view || null;
    // The viewfinder's gate reads the start view.
    this.hud.refresh();
    this._showSavedViews(this.savedViews);
  }

  /** The ring under the token whose turn it is (none while it is hidden from the user). */
  _applyTurn() {
    const active = this.combat.activeToken;
    for (const object of this.store.all()) {
      if (object instanceof TokenObject) object.setTurn(object.id === active);
    }
  }

  /**
   * Open one of the GM's drawers (the token or the prop picker); the other one closes.
   * @param {"tokens" | "props"} which
   */
  openPicker(which) {
    if (!this.access.mayManage) return;
    // One drawer at a time: the other picker, or a plugin's drawer, closes.
    this.drawers.show(which);
  }

  /**
   * Put the element into its layer's container.
   * @param {TableObject} object
   */
  _place(object) {
    // A kind may have a container of its own (`KindDef.container`: GM info above the tokens).
    const container = object.kindDef.container;
    const layer = (container && this.containers.get(container)) || this.layers[object.data.layer] || this.layers.objects;
    if (object.element.parentElement === layer) return;
    layer.append(object.element);
    // A dragged token's ghost moves to the new layer with it.
    if (object instanceof TokenObject && object.ghostElement) object.element.after(object.ghostElement);
  }

  /** @param {TableObject} object */
  _applyPermissions(object) {
    const access = this.access;
    object.setViewer({
      seesHidden: access.seesHidden,
      mayManage: access.mayManage,
      canEdit: access.mayEdit(object),
      canEditContent: access.mayEditContent(object),
    });
    object.kindDef.accessChanged(this, object);
  }

  /**
   * Snapped position for a moved object, as the battlemap under it says (`snapMove`): the map
   * decides for everyone; only the GM moves freely, with `free` (Alt held).
   * @param {TableObject} object
   * @param {Transform} box
   * @param {boolean} [free]  the user asked for a free move
   * @returns {{x: number, y: number} | null}
   */
  _snap(object, box, free = false) {
    if (free && this.access.mayManage) return null;
    // Effect markers and GM info never snap (their kind's `snap`).
    if (!object.kindDef.snaps(object.data.data)) return null;
    return snapMove(this.store.all().map((other) => other.data), object.data, box);
  }

  /**
   * The world rectangle the user sees of the table, without what the inspector, side panels,
   * the HUD bar and other table chrome over the viewport cover (`uncoveredArea`).
   * @returns {import("./PropMotion.js").Rect}
   */
  _uncoveredView() {
    const viewport = this.viewport.getBoundingClientRect();
    /** @type {{left: number, top: number, right: number, bottom: number}[]} */
    const covers = [];
    for (const element of this.root.querySelectorAll(TABLE_CHROME)) {
      if (!(element instanceof HTMLElement) || element.hidden || !shown(element)) continue;
      const rect = element.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0) covers.push(rect);
    }
    const free = uncoveredArea(viewport, covers);
    const topLeft = this.camera.screenToWorld(free.left, free.top);
    const bottomRight = this.camera.screenToWorld(free.right, free.bottom);
    return { x: topLeft.x, y: topLeft.y, width: bottomRight.x - topLeft.x, height: bottomRight.y - topLeft.y };
  }

  /**
   * Where a new token dropped at a world point (its centre) goes: into the cell under the point
   * when the battlemap there snaps (`snapDrop`).
   * @param {{x: number, y: number}} at
   * @returns {{x: number, y: number}}
   */
  _snapDrop(at) {
    return snapDrop(this.store.all().map((object) => object.data), at) || at;
  }

  /**
   * What a double click on an object of the table does (also the second press `_guardChrome`
   * takes for the table): a path enters or edits its nodes, a character, foe or pet token
   * opens its panel. Nothing else, no ping.
   * @param {TableObject | null | undefined} object
   * @param {{target: EventTarget | null, clientX: number, clientY: number}} at
   */
  _doubleClickOn(object, at) {
    if (object?.kindDef.doubleClick(this, object, at)) return;
    if (this.canOpenCharacter(object)) this.openCharacter(object);
  }

  /**
   * A press on the table can open chrome right under the pointer: selecting a token shows the
   * Inspector, which covers a token near the right edge. Then the press's release, and the further
   * presses of a double (or triple) click, land on that chrome instead of the table.
   *
   * - The release still ends the table's press (no long-press ping, no drag left open).
   * - A press outside the table at the spot of the last press on the table, within the
   *   double-click time or counted as a double click by the browser (`PressGuard.echo`), belongs
   *   to the table. The second one is replayed as the double click on the table; a third one is
   *   only swallowed. Such a press, its release, its click and double click reach nothing else
   *   (`PressGuard.swallows`), so no setting changes by accident, however long it is held.
   *   Anything that was on screen at the first press could not be under it then, as that press
   *   hit the table.
   * @param {(event: PointerEvent) => void} release  the table's own release handling
   * @param {(event: PointerEvent) => void} cancel
   */
  _guardChrome(release, cancel) {
    const guard = this.pressGuard;
    const offTable = (/** @type {Event} */ event) => !(event.target instanceof Node && this.viewport.contains(event.target));
    // The chrome a kind lays on the table (the GM info card) opens with a click on the table, under
    // the pointer on a phone (a bottom sheet): a second press there is chrome's too. Its release
    // passes through the table as before.
    const onChrome = (/** @type {Event} */ event) =>
      offTable(event) || (event.target instanceof Node && [...this.chrome].some((part) => part.open() && part.element.contains(/** @type {Node} */ (event.target))));
    const stop = (/** @type {Event} */ event) => {
      event.preventDefault();
      event.stopPropagation();
    };
    /** The pointer of the last press off the table (a mouse's events after it carry none). */
    let pointerOff = 1;
    window.addEventListener("pointerup", (event) => {
      if (!offTable(event)) return;
      release(event);
      this.transformer.release(event);
    }, true);
    window.addEventListener("pointercancel", (event) => {
      if (!offTable(event)) return;
      cancel(event);
      this.transformer.release(event);
    }, true);
    window.addEventListener("pointerdown", (event) => {
      guard.swallows("pointerdown", event.pointerId);
      if (event.button !== 0 || !onChrome(event)) return;
      pointerOff = event.pointerId;
      const touch = isTouch(event);
      const hit = guard.echo({ x: event.clientX, y: event.clientY, at: event.timeStamp, touch });
      if (!hit) return;
      stop(event);
      guard.startSwallow(event.pointerId);
      if (hit.act) this._replayDoubleClick(hit.value, event, touch);
    }, true);
    // A slow double click: the browser counts the second press (`detail`) after the system's
    // double-click time, which may be longer than DOUBLE_CLICK_MS.
    window.addEventListener("mousedown", (event) => {
      if (!event.isTrusted) return;
      if (guard.swallows("mousedown", null)) {
        stop(event);
        return;
      }
      if (event.button !== 0 || event.detail < 2 || !onChrome(event)) return;
      const hit = guard.echo({ x: event.clientX, y: event.clientY, at: event.timeStamp, touch: false, count: event.detail });
      if (!hit) return;
      stop(event);
      guard.startSwallow(pointerOff);
      if (hit.act) this._replayDoubleClick(hit.value, event, false);
    }, true);
    for (const type of ["pointerup", "pointercancel", "mouseup", "click", "dblclick", "contextmenu"]) {
      window.addEventListener(type, (event) => {
        if (!event.isTrusted) return;
        const pointerId = type.startsWith("pointer") ? /** @type {PointerEvent} */ (event).pointerId : null;
        if (guard.swallows(type, pointerId, event.timeStamp, /** @type {MouseEvent} */ (event).detail)) stop(event);
      }, true);
    }
    // A key ends a release that made no click: the next click may be the key's own.
    window.addEventListener("keydown", () => guard.keyPressed(), true);
  }

  /**
   * The double click of a guarded press, on what the first press hit: replayed there while it is
   * still on the table, so a note or a GM info pin starts editing as with an ordinary double
   * click, and the table's own handler opens a token's panel or edits a path. A finger's
   * double-tap is the table's (`TouchTaps`), which ignores the browser's double click after taps.
   * @param {{objectId: string | null, target: Element}} first  what the first press hit
   * @param {MouseEvent} event  the guarded press
   * @param {boolean} touch
   */
  _replayDoubleClick(first, event, touch) {
    this.taps.lastTap = null;
    const at = { target: first.target, clientX: event.clientX, clientY: event.clientY };
    const connected = first.target.isConnected;
    if (connected) {
      first.target.dispatchEvent(new MouseEvent("dblclick", { bubbles: true, cancelable: true, clientX: at.clientX, clientY: at.clientY, detail: 2 }));
    }
    if (touch || !connected) this._doubleClickOn(first.objectId ? this.store.get(first.objectId) : null, at);
  }

  _bindInput() {
    const viewport = this.viewport;
    const { taps, marquee } = this;
    viewport.addEventListener("pointerdown", (event) => this._onPointerDown(event));
    viewport.addEventListener("pointermove", (event) => {
      taps.longPressMove(event);
      this.pressGuard.moved({ x: event.clientX, y: event.clientY, touch: isTouch(event) });
      taps.tapMove(event);
      marquee.move(event);
      taps.panMove(event);
      this.imageOverlays.move(event);
      this.tools.pointer("pointerMove", event, () => this._worldAt(event));
    });
    /** @param {PointerEvent} event */
    const release = (event) => {
      taps.cancelLongPress(event.pointerId);
      // A click on a point leaves the selection as it is.
      const clicked = this.imageOverlays.release(event);
      marquee.end(event, clicked);
      taps.panEnd(event, clicked);
      taps.tapEnd(event);
      this.tools.pointer("pointerUp", event, () => this._worldAt(event));
    };
    /** @param {PointerEvent} event */
    const cancel = (event) => {
      taps.cancelLongPress(event.pointerId);
      taps.cancelTap(event.pointerId);
      marquee.end(event, true);
      taps.panEnd(event, true);
      this.imageOverlays.dropPress();
    };
    viewport.addEventListener("pointerup", release);
    viewport.addEventListener("pointercancel", cancel);
    this._guardChrome(release, cancel);
    viewport.addEventListener("contextmenu", (event) => this._onContextMenu(event));
    // A hovered token shows its portrait button (Transformer), for the mouse only.
    viewport.addEventListener("pointerover", (event) => {
      if (event.pointerType !== "mouse") return;
      const element = /** @type {HTMLElement} */ (event.target).closest?.("[data-object-id]");
      const object = element ? this.store.get(/** @type {HTMLElement} */ (element).dataset.objectId || "") : undefined;
      this.transformer.hover(object?.kind === "token" ? object.id : null);
    });
    viewport.addEventListener("pointerleave", () => {
      this.transformer.hover(null);
      this.imageOverlays.leave();
    });
    // The middle button only pans: no autoscroll, no paste, no link opened in a new tab.
    for (const type of ["mousedown", "auxclick"]) {
      viewport.addEventListener(type, (event) => {
        if (/** @type {MouseEvent} */ (event).button === 1) event.preventDefault();
      });
    }
    viewport.addEventListener("dblclick", (event) => {
      // Two taps are handled as a double-tap already (`TouchTaps.doubleTap`).
      if (performance.now() - this.taps.lastTapAt < 1000) return;
      // A tool's double click first (the pen finishes the drawn path).
      if (this.tools.doubleClick(event)) return;
      // A double click whose second press was held into a ping opens nothing.
      if (this.taps.pressFired) return;
      this._doubleClickOn(this._objectAt(event), event);
    });
    viewport.addEventListener("table-object-edit", (event) => {
      const { id, patch } = /** @type {CustomEvent} */ (event).detail;
      if (this.access.readOnly || (patch.data && !this.access.mayEditContent(this.store.get(id)))) return;
      this.store.patchLocal(id, patch);
      this.sync.update(id, patch);
    });
    // Editing a text label ended without text: it would show nothing, so it goes.
    viewport.addEventListener("table-label-empty", (event) => {
      const object = this.store.get(/** @type {CustomEvent} */ (event).detail.id);
      if (!object || !this.access.mayCopyOrDelete(object)) return;
      this.sync.delete(object.id);
      this.selection.remove(object.id);
    });
    window.addEventListener("keydown", (event) => this._onKeyDown(event));
    window.addEventListener("copy", (event) => this._onCopy(event));
    window.addEventListener("keyup", (event) => {
      if (event.code === "Space") this._setSpace(false);
      if (event.code in KEY_PAN_DIRECTIONS) this._setPanKey(event.code, false);
      else if (event.key === "Shift") {
        this._setKeyPanFast(false);
        this.taps.setShift(false);
      }
    });
    window.addEventListener("blur", () => {
      this._setSpace(false);
      this._stopKeyPan();
      // Shift may be let go elsewhere: a long press firing later would pull the players' view.
      this.taps.setShift(false);
    });
  }

  /**
   * A press on the table goes down the tool chain (`_mountTools`) until a tool takes it.
   * @param {PointerEvent} event
   */
  _onPointerDown(event) {
    this.tools.pointerDown(event, this._worldAt(event));
  }

  /**
   * The world point under a pointer event.
   * @param {{clientX: number, clientY: number}} event
   */
  _worldAt(event) {
    const rect = this.camera.rect;
    return this.camera.screenToWorld(event.clientX - rect.left, event.clientY - rect.top);
  }

  /** A second finger came down: whatever the first one started ends, the pinch takes over. */
  _onPinchStart() {
    this.pressGuard.forget();
    this.stepArrows.suspend(true);
    this.taps.pinchStarted();
    this.marquee.drop();
    this.imageOverlays.dropPress();
    this.transformer.finish();
  }

  /** A master plot's table: staff prepare it for adopting campaigns, without players or combat. */
  get isMaster() {
    return this.store.isMaster;
  }

  /**
   * Create an empty note centred on a world position; it is selected and its text edited once it
   * arrives, as a label's.
   * @param {{x: number, y: number}} at
   */
  async addNote(at) {
    if (!this.access.may("note", "create")) return;
    const id = await this.sync.create("note", {
      x: Math.round(at.x - NOTE_SIZE.width / 2),
      y: Math.round(at.y - NOTE_SIZE.height / 2),
      ...NOTE_SIZE,
      data: { ...this.access.allowedLook("note", this.looks.get("note")), text: "" },
    });
    if (id) this._editWhenAdded(id);
  }

  /**
   * A text label centred on a world position, in the look the user last gave a label as far as
   * they may set it (without one, the label style's own: noteStyles.js); it is selected and its
   * text edited once it arrives (a label without text would show nothing).
   * @param {{x: number, y: number}} at
   */
  async addLabel(at) {
    if (!this.mayAddLabel) return;
    const data = { ...this.access.allowedLook("note", this.looks.get("label")), style: LABEL_STYLE, text: "" };
    const px = NOTE_SIZES[readNoteLook(data).size].px;
    const width = Math.round(LABEL_LETTERS * px * 0.6 + px);
    const height = Math.round(px * 1.25);
    const id = await this.sync.create("note", {
      x: Math.round(at.x - width / 2),
      y: Math.round(at.y - height / 2),
      width,
      height,
      data,
    });
    if (id) this._editWhenAdded(id);
  }

  /**
   * Select the new note `id` and edit its text, with the focus in it, once it is on the table.
   * @param {string} id
   */
  _editWhenAdded(id) {
    const ready = () => {
      const object = this.store.get(id);
      if (!(object instanceof NoteObject)) return false;
      this.selection.set([id]);
      // Once its element is on the table, where the text can take the focus.
      requestAnimationFrame(() => {
        if (object.element.isConnected && this.access.mayEditContent(object)) object.startEditing();
      });
      return true;
    };
    if (ready()) return;
    const off = this.store.on("added", () => {
      if (ready()) off();
    });
    window.setTimeout(off, 5000);
  }

  /**
   * Whether the user may add a text label: create notes, choose their style (a label is one)
   * and write their text (a label without text is removed). The rest of its look takes the
   * label style's defaults where they may not choose it.
   */
  get mayAddLabel() {
    const access = this.access;
    return access.may("note", "create") && access.may("note", "style") && access.may("note", "text");
  }

  /**
   * A note whose text, rendered text, look or box changed (here, on the server, in another tab)
   * fits its text on the next frame (`NoteObject.textFit`): a text label takes the height of its
   * text, a paper too low for its text grows. Whoever may change the note writes the fit; height
   * and position are not part of what a label's fit watches, so the write ends there (two tabs
   * that measure alike write the same height). A paper's height is watched, so one made lower
   * than its text (by hand, by the server's estimate, by an older page) grows again, and since
   * papers only grow, two tabs that measure apart end at the larger height.
   * A fresh state writes nothing: its labels are noted, not refitted, and its papers grow on this
   * page only (`ObjectStore.showLocal`), as they do for whoever may not change them. Such a
   * paper's key is forgotten, so the next upsert, which brings the stored height back, fits it
   * again (and writes the fit where the user may change the note).
   * @param {import("./objects/TableObject.js").TableObject} object
   */
  _watchNote(object) {
    if (!(object instanceof NoteObject)) {
      this._noteFits.delete(object.id);
      return;
    }
    const label = isLabel(object.data.data);
    const { data, html, width, height } = object.data;
    const key = JSON.stringify([data.text, html, data.style, data.size, data.font, width, label ? null : height]);
    if (this._noteFits.get(object.id) === key) return;
    this._noteFits.set(object.id, key);
    const fresh = this.store.applyingState;
    if (fresh && label) return;
    if (!this._notesToFit.size) {
      requestAnimationFrame(() => {
        const notes = [...this._notesToFit];
        this._notesToFit.clear();
        for (const [id, write] of notes) this._fitNote(id, write);
      });
    }
    this._notesToFit.set(object.id, !fresh || this._notesToFit.get(object.id) === true);
  }

  /**
   * @param {string} id
   * @param {boolean} write  the fit is written where the user may change the note
   * @param {boolean} [waited]  its font was waited for already
   */
  _fitNote(id, write, waited = false) {
    const object = this.store.get(id);
    if (!(object instanceof NoteObject)) return;
    const mayWrite = write && this.access.mayEdit(object);
    // A label's fit is written or nothing; a paper's shows on every page.
    if (!mayWrite && isLabel(object.data.data)) return;
    // A web font that has not arrived yet would measure the fallback font's lines and fit a
    // wrong height: measure once it is there (or failed to come).
    const font = waited ? "" : noteFont(object);
    if (font) {
      document.fonts.load(font).catch(() => []).then(() => this._fitNote(id, write, true));
      return;
    }
    const fit = object.textFit();
    // Not laid out (off screen, being edited): try again at its next change.
    if (fit === undefined) this._noteFits.delete(id);
    if (!fit) return;
    if (mayWrite) {
      this.store.patchLocal(id, fit);
      this.sync.update(id, fit);
    } else {
      this.store.showLocal(id, fit);
      // The server still has the old height, and its next upsert of the note brings it back:
      // that one must fit again, so the key of the shown height is forgotten.
      this._noteFits.delete(id);
    }
  }

  /**
   * A text label that became a paper gets at least a paper's small size, around its centre.
   * @param {string} id
   */
  _fitPaper(id) {
    const object = this.store.get(id);
    if (!(object instanceof NoteObject) || isLabel(object.data.data) || !this.access.mayEdit(object)) return;
    const { x, y, width, height } = object.data;
    const w = Math.max(width, NOTE_SIZE.width / 2);
    const h = Math.max(height, NOTE_SIZE.height / 2);
    if (w === width && h === height) return;
    const fit = { x: round2(x - (w - width) / 2), y: round2(y - (h - height) / 2), width: w, height: h };
    this.store.patchLocal(id, fit);
    this.sync.update(id, fit);
  }

  /**
   * What a library can keep an object as (GM only, one object at a time): every library's keep
   * kind that takes the object's kind, each with its words ("Keep as Handout …", with the
   * library's name when more than one library keeps). None for an object known to be kept
   * (`keptObjects`): the inspector shows it as kept instead.
   * @param {import("./objects/TableObject.js").TableObject} object
   * @returns {{label: string, run: () => void}[]}
   */
  keepActions(object) {
    if (!this.access.mayManage || !this.host.library || this.keptObjects.has(object.id)) return [];
    const targets = keepTargets(this.libraries, object.kind, object.data.layer);
    const named = new Set(targets.map((target) => target.library.id)).size > 1;
    return targets.map((target) => ({ label: keepLabel(target, named), run: () => this.keepInLibrary(object, target) }));
  }

  /**
   * Whether the GM can give the object a new version of its file here.
   * @param {import("./objects/TableObject.js").TableObject} object
   */
  canReplaceFile(object) {
    return this.access.mayManage && IMAGE_KINDS.has(object.kind) && Boolean(object.data.url && this.host.files?.replace);
  }

  /**
   * "Replace file…": ask for the new file (ReplaceDialog.js) and send it.
   * @param {import("./objects/TableObject.js").TableObject} object
   */
  async replaceFile(object) {
    if (!this.canReplaceFile(object)) return;
    const { url, name = "" } = object.data;
    const target = { name, url: String(url), map: object.kind === "map" };
    const replaced = await this.replaceDialog.open(target, async (file) => {
      const replace = this.host.files?.replace;
      if (!replace) throw new Error(t("readOnly.refused"));
      this.store.upsert(await replace(object.id, file));
    });
    if (replaced) this.hud.notify(t("replace.done"), "info");
  }

  /**
   * "Keep as …": ask the name (the object's to start with), then keep the object in the library.
   * The object comes back with what the host now adds to it.
   * @param {import("./objects/TableObject.js").TableObject} object
   * @param {{library: import("./types.js").LibraryInfo, kind: import("./types.js").LibraryKeepKind}} target
   */
  async keepInLibrary(object, target) {
    const library = this.host.library;
    if (!this.access.mayManage || !library) return;
    const name = await this.keepAsPrompt.open(object.data.name || "", t("library.keepTitle", { label: target.kind.label }));
    if (name === null || !this.access.mayManage || !this.store.get(object.id)) return;
    try {
      const answer = await library.keep(target.library.id, { object: object.id, kind: target.kind.kind, name });
      // The library's name for it, else the one entered, and its link.
      this._rememberKept(object.id, { name: answer.kept.name || name, url: answer.kept.url });
      if (answer.object) this.store.upsert(answer.object);
      this.hud.notify(t("library.kept", { name, label: target.kind.label }), "info");
    } catch (error) {
      // Kept before: the library's text and a link to what it kept.
      const already = alreadyKept(error);
      if (already) {
        this._rememberKept(object.id, already, object.data.name);
        this.hud.notify(already.message, "info", false, already.url ? { href: already.url, text: t("library.openKept") } : null);
        return;
      }
      this.hud.notify(libraryErrorText(error, "keep"), "error");
    }
  }

  /**
   * Note what a library kept of an object (`keptObjects`), named after the object when the
   * library says no name, and show it in the inspector.
   * @param {string} id
   * @param {{name: string, url: string | null}} kept
   * @param {string} [fallback]  the object's name
   */
  _rememberKept(id, { name, url }, fallback = "") {
    this.keptObjects.set(id, { name: name || fallback.trim(), url });
    if (this.selection.has(id)) this.inspector.update();
  }

  /**
   * Register the core's own chrome through the mount points the plugins use (SPEC §7.9): the
   * "Add" menu's groups and entries, the HUD's buttons and the Appearance tab's cursor section
   * (the settings dialog registers its tabs itself, `_mountModals` the modal layers). Then the HUD
   * and the looks panel show what the mount points hold, and the "Add" menu follows them.
   */
  _mountCore() {
    const mounts = this.mounts;
    Object.entries(ADD_GROUPS).forEach(([id, label], index) => mounts.addGroups.register(id, { label, order: (index + 1) * 10 }, CORE_OWNER));
    for (const { id, ...def } of this._coreAddEntries()) mounts.addMenu.register(id, def, CORE_OWNER);
    const hud = this.hud;
    /** @type {[string, import("./plugins/mounts.js").HudButtonDef][]} */
    const buttons = [
      ["add", { label: "add.open", group: "create", element: hud.add, gate: () => this.addMenu.hasEntries }],
      // Once the state is in, or on a read-only page: the Performance tab is everyone's.
      ["settings", { label: "settings.open", group: "settings", element: hud.settings, gate: (access) => access.readOnly || this.store.table !== null }],
      // The dice log shows itself while the user may read it (`Hud.setDiceLog`): no gate.
      ["dice-log", { label: "diceLog.title", group: "panels", element: hud.diceLog }],
      ["selection-mode", { label: "selection.tokens", group: "tools", element: hud.selectionMode, gate: (access) => !access.readOnly }],
      [
        "views",
        {
          label: "views.title",
          group: "find",
          element: hud.views,
          gate: (access) => access.hasViews || !!this.startView,
          update: (access) => hud.labelViews(access.hasViews),
        },
      ],
    ];
    for (const [id, def] of buttons) mounts.hud.register(id, def, CORE_OWNER);
    if (this.cursorSection) {
      const section = this.cursorSection;
      mounts.looks.register("cursor", { label: "cursor.title", element: section.element, show: (prefs) => section.show(/** @type {any} */ (prefs)) }, CORE_OWNER);
    }

    hud.bind(mounts);
    this.looksPanel?.bind(mounts);
    const showEntries = () => {
      const access = this.access;
      const at = () => this.camera.center();
      const headings = Object.fromEntries(mounts.addGroups.list().map(({ id, def }) => [id, def.label]));
      this.addMenu.setEntries(
        mounts.addEntries().map(({ id, def, owner }) => ({
          id,
          label: def.label,
          text: owner === CORE_OWNER ? def.text : def.label,
          icon: def.icon,
          group: def.group,
          when: () => !def.when || def.when(access) === true,
          run: () => def.run(at()),
        })),
        headings,
      );
      // Without an entry left the menu closes and its button goes (the slot's gate).
      if (!this.addMenu.hasEntries) this.addMenu.close();
      hud.refresh();
    };
    mounts.addMenu.on("change", showEntries);
    mounts.addGroups.on("change", showEntries);
    mounts.on("access", showEntries);
    showEntries();
  }

  /**
   * Register the core's context menu contributions (`ui.contextMenu`, `TableMenu.register`); an
   * open menu closes when the table turns read-only.
   */
  _mountMenus() {
    this.tableMenu.register(this.mounts);
    this.mounts.on("access", (access) => {
      if (access.readOnly) this.menu.close();
    });
  }

  /**
   * Register the token and prop pickers as the core's drawers (`ui.drawer`): who manages the
   * table opens them (`openPicker`), and they close when that ends.
   */
  _mountDrawers() {
    for (const [id, picker, label] of /** @type {const} */ ([["tokens", this.tokenPicker, "tokens.title"], ["props", this.propPicker, "props.title"]])) {
      this.mounts.drawers.register(id, {
        label: t(label),
        gate: (access) => access.mayManage,
        open: () => picker.toggle(true),
        close: () => picker.toggle(false),
        isOpen: () => picker.isOpen,
      }, CORE_OWNER);
      // Escape in the picker (its search field too) closes it.
      picker.element.addEventListener("keydown", (event) => this.drawers.escapeKey(event));
    }
    this._mountCharacters();
  }

  /**
   * The "Characters" drawer (`CharactersDrawer`), where the host switches it on
   * (`host.docs.characters`): the actors of the game's system, opened by the button the page puts
   * beside the way back. Online only, since the list comes through the socket.
   */
  _mountCharacters() {
    const docs = this.host.docs;
    const sync = /** @type {any} */ (this.sync);
    if (!docs?.characters || !docs.system || typeof sync.request !== "function" || typeof sync.send !== "function") return;
    const system = docs.system;
    this.mounts.drawers.register("characters", {
      label: t("characters.title"),
      opener: () => this._charactersButton ?? null,
      mount: (body) => {
        const drawer = new CharactersDrawer({
          sync: { request: (message, options) => sync.request(message, options), send: (message) => sync.send(message), on: (event, handler) => sync.on(event, handler) },
          system,
          creatable: () => this.host.docs?.creatable ?? [],
          title: (item) => this._docTitle(item),
          isGm: () => this.access.isGm,
          mayCreate: () => this.mayCreateDocuments(),
          onCreate: (item) => void this.createDocument(item),
          onOpen: (ref, name) => this.openSheetRef(ref, name),
          onPlace: this.tokenPicker ? (ref) => this.tokenPicker.place(ref, this.camera.center(), true) : null,
        });
        const dispose = drawer.mount(body);
        this._charactersButton?.setAttribute("aria-expanded", "true");
        return () => {
          dispose();
          this._charactersButton?.setAttribute("aria-expanded", "false");
        };
      },
    }, CORE_OWNER);
    const toggle = /** @type {HTMLElement | null} */ (globalThis.document?.querySelector?.("[data-table-characters]") ?? null);
    if (!toggle) return;
    this._charactersButton = toggle;
    toggle.hidden = false;
    toggle.addEventListener("click", () => {
      if (this.drawers.openId === "characters") this.drawers.closeOpen();
      else this.drawers.show("characters");
    });
  }

  /**
   * The view tool's key for the roll field: T opens the dice log with the cursor in it. Only
   * where the host switches the field on (`host.dice.roller`), so elsewhere T stays free for a
   * host's or a plugin's tool (D12).
   *
   * @returns {import("./tools.js").KeyBinding[]}
   */
  _rollerKeys() {
    if (!this.diceLog?.hasRoller) return [];
    return [
      {
        key: "t",
        run: (event) => {
          if (!this.diceLog?.openRoller()) return false;
          event.preventDefault();
        },
      },
    ];
  }

  /**
   * Register the core's tools (SPEC §7.8), in chain order: a press goes to them until one takes
   * it, a key to their keys, Escape to their `escape` (the first that closes something). Each
   * keeps its place of the fixed chains before them (`test_input_order.mjs`):
   *
   * - modal: a gesture under way (a second finger, a measurement, a drag, a pan, the marquee)
   *   and the middle button's pan, the GM info search's key, a finger's tap, (the plugins'
   *   bundled kinds' tools: the dice keys, the pen while drawing and a path's edit mode, right
   *   before) the pan keys (and Space), the table's controls, a read-only table (it pans);
   * - draw: fitting the grid of a map (then the plugins' drawing tools: the measure plugin's
   *   ruler);
   * - object: the character panel's Escape, the press (focus, Space pan, the long press), select
   *   and move (handles, a finger, an object; Delete; Escape);
   * - background: the marquee, the view keys (Home, zoom).
   */
  _mountTools() {
    const tools = this.tools;
    /** @param {string} id @param {import("./tools.js").ToolDef} def */
    const core = (id, def) => tools.register(id, def, CORE_OWNER);
    /** Reserved keys: taken by a core tool's state keys (`keyDown`), named for the conflict check. */
    const reserve = (/** @type {string[]} */ keys, mod = "") => keys.map((key) => ({ key, mod }));
    /** What the press under way hit: `press` finds it, `select` and `marquee` use it. */
    /** @type {{target: Element, object: TableObject | null}} */
    let press = { target: /** @type {any} */ (null), object: null };
    const focus = () => this.viewport.focus({ preventScroll: true });

    core("gestures", {
      slot: "modal",
      readOnlyCancel: true,
      cancel: () => {
        this.transformer.cancel();
        this.marquee.drop();
        this.imageOverlays.dropPress();
      },
      keys: reserve(["Escape"], "any"),
      pointerDown: (event) => {
        // A second finger (pinch, two-finger pan) is no long press.
        if (this.taps.press && event.pointerId !== this.taps.press.pointerId) this.taps.cancelLongPress();
        if (this.transformer.isActive || this.camera.isPanning || this.marquee.active) return true;
        // The middle button pans anywhere on the table: over objects, handles and their controls too.
        if (event.button !== 1) return false;
        event.preventDefault();
        focus();
        this.camera.startPan(event);
        return true;
      },
      escape: () => {
        if (!this.transformer.isActive) return false;
        this.transformer.cancel();
        return true;
      },
    });
    core("taps", {
      slot: "modal",
      // A finger may tap (and tap twice): on the table and its objects, not on its controls. On a
      // read-only table a tap only shows a character, foe or pet token's portrait button
      // (`TouchTaps.viewerTap`).
      pointerDown: (event) => {
        const target = /** @type {Element} */ (event.target);
        if (isTouch(event)) this.taps.trackTap(event, event.isPrimary && !this.tools.active && !target.closest(INTERACTIVE));
        return false;
      },
    });
    core("pan", {
      slot: "modal",
      keyDown: (event) => this._panKey(event),
      keys: reserve(["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "a", "d", "w", "s", "h", "l", "k", "j", " "]),
    });
    core("controls", {
      slot: "modal",
      // The table's controls (the overlay's bars, the token toggle, buttons) keep their presses.
      pointerDown: (event) => !!(/** @type {Element} */ (event.target).closest(INTERACTIVE)),
    });
    core("read-only", {
      slot: "modal",
      // A read-only table is only looked at: every press pans, nothing selects, pings or
      // measures. A kind may keep its click (`readOnlyClick`: a GM info pin opens its card to read).
      pointerDown: (event) => {
        if (!this.access.readOnly) return false;
        const kind = /** @type {HTMLElement | null} */ (/** @type {Element} */ (event.target).closest("[data-kind]"))?.dataset.kind;
        if (event.button === 0 && !(kind && kindDef(kind).readOnlyClick)) {
          event.preventDefault();
          focus();
          this.camera.startPan(event);
          // A point of a plugin's overlay can be clicked here too: that only looks.
          this.imageOverlays.press(event, this._pressedObject(event));
        }
        return true;
      },
    });

    core("map", {
      slot: "draw",
      readOnlyCancel: true,
      cancel: () => {
        if (this.mapPanel.fitting) this.mapPanel.cancelFit();
      },
      // "Fit grid": a drag on the map sets its cells.
      pointerDown: (event) => this.mapPanel.handlePointerDown(event),
      escape: () => {
        if (!this.mapPanel.fitting) return false;
        this.mapPanel.cancelFit();
        return true;
      },
    });

    core("character-panel", {
      slot: "object",
      escape: () => {
        if (!this.characterPanel?.isOpen) return false;
        this.characterPanel.close();
        return true;
      },
    });
    core("press", {
      slot: "object",
      pointerDown: (event) => {
        const target = /** @type {Element} */ (event.target);
        const object = this._pressedObject(event);
        press = { target, object };
        focus();
        if (event.button === 0 && this._spaceHeld) {
          event.preventDefault();
          this.camera.startPan(event);
          return true;
        }
        if (event.button !== 0) return true;
        if (event.isPrimary) {
          this.pressGuard.tablePress(
            { x: event.clientX, y: event.clientY, at: event.timeStamp, touch: isTouch(event) },
            { objectId: object?.id ?? null, target },
          );
          // Held still, a left press pings and a finger opens the context menu: on the table,
          // objects and handles.
          this.taps.startLongPress(event, object || null);
        }
        return false;
      },
    });
    core("image-points", {
      slot: "object",
      // A press on a point of a plugin's overlay is watched, not taken: it selects, drags and
      // pans as ever, and its release says whether it was a click.
      pointerDown: (event) => {
        this.imageOverlays.press(event, press.target.closest("[data-handle]") ? null : press.object);
        return false;
      },
    });
    /** Delete and Backspace delete the selection, on the table itself (`_keyOnTable`). */
    const deleteKey = (/** @type {KeyboardEvent} */ event) => {
      // With a panel's control focused (Inspector, settings, HUD) the key belongs to that
      // control, not to the selection.
      if (this.selection.size && this._keyOnTable(event.target)) {
        event.preventDefault();
        this.deleteSelection();
      }
    };
    core("select", {
      slot: "object",
      pointerDown: (event) => {
        const { target, object } = press;
        const handle = /** @type {HTMLElement | null} */ (target.closest("[data-handle]"));
        if (handle) {
          this.transformer.startHandle(event, handle);
          return true;
        }
        if (isTouch(event)) {
          this.taps.touchDown(event, object);
          return true;
        }
        if (!object || object.data.locked || !this.access.sees(object)) return false;
        if (event.shiftKey) this.selection.toggle(object.id);
        else {
          if (!this.selection.has(object.id)) this.selection.set([object.id]);
          this.transformer.startMove(event, object.id);
        }
        return true;
      },
      keys: [{ key: "Delete", mod: "any", run: deleteKey }, { key: "Backspace", mod: "any", run: deleteKey }],
      // The selection goes (the GM info card's tool comes first, `gminfo`).
      escape: () => {
        if (!this.selection.size) return false;
        this.selection.clear();
        return true;
      },
    });

    core("drawer", {
      slot: "background",
      // Escape on the table closes the open drawer (the token or prop picker), after the
      // selection.
      escape: () => this.drawers.closeOpen(),
    });
    core("marquee", {
      slot: "background",
      pointerDown: (event) => {
        this.marquee.start(event, press.object);
        return true;
      },
    });
    core("view", {
      slot: "background",
      keys: [
        {
          key: "Home",
          mod: "any",
          run: (event) => {
            event.preventDefault();
            this.fitAll();
          },
        },
        ...this._rollerKeys(),
        { key: "+", mod: "any", run: () => this._zoomStep(ZOOM_STEP) },
        { key: "=", mod: "any", run: () => this._zoomStep(ZOOM_STEP) },
        { key: "-", mod: "any", run: () => this._zoomStep(1 / ZOOM_STEP) },
      ],
    });
    // The plugins' tools' HUD buttons (the ruler's too) show the active tool.
    tools.on("active", () => {
      this.hud.refresh?.();
      this.imageOverlays.hoverLater();
    });
  }

  /**
   * The object a press hit; a finger also hits a small token next to it.
   * @param {PointerEvent} event
   * @returns {TableObject | null}
   */
  _pressedObject(event) {
    const element = /** @type {HTMLElement | null} */ (/** @type {Element} */ (event.target).closest("[data-object-id]"));
    const hit = element ? this.store.get(element.dataset.objectId || "") : undefined;
    return (isTouch(event) ? touchTarget(this.store.all(), this.camera, event.clientX, event.clientY, hit) : hit) || null;
  }

  /**
   * Register the core's modal layers (`ui.modals`): while one is open, the table's keys stay off
   * (`_modalOpen`). Each is asked when a key comes, so the components may come later.
   */
  _mountModals() {
    /** @type {[string, () => unknown][]} */
    const modals = [
      ["showcase", () => this.showcase?.isModal],
      ["settings", () => this.settings?.isOpen],
      ["access", () => this.accessDialog?.isOpen],
      ["library-picker", () => this.libraryPicker?.isOpen],
      ["upload", () => this.uploadDialog?.isOpen],
      ["keep-as", () => this.keepAsPrompt?.isOpen],
      ["replace-file", () => this.replaceDialog?.isOpen],
    ];
    for (const [id, isOpen] of modals) this.mounts.modals.register(id, { isOpen: /** @type {any} */ (isOpen) }, CORE_OWNER);
  }

  /**
   * The core's entries of the "Add" menu (`ui.addMenu`, registered by `_mountCore`), in menu
   * order; entries of one group stay together under the group's heading (`ADD_GROUPS`). Groups and
   * the entries in them run from the most used down. A new kind of content is one more entry here.
   * Like a plugin's, `when` and `run` get the access and the point the view is centred on; these
   * read the table's own.
   * @returns {({id: string} & import("./plugins/mounts.js").AddMenuDef)[]}
   */
  _coreAddEntries() {
    // The paste/drop rule: whoever may upload adds media, notes and library content.
    const gm = () => this.uploader.enabled();
    const access = this.access;
    /** A listing the host offers; without it, its entry is hidden (SPEC §3.5). @param {"tokens" | "props"} feature */
    const hosted = (feature) => !!this.host[feature];
    return [
      // The campaign's characters, NPCs, foes and pets as tokens: the GM's most used entry.
      { id: "tokens", label: "tokens.open", icon: "pawn", group: "pieces", when: () => access.mayManage && hosted("tokens"), run: () => this.openPicker("tokens") },
      { id: "props", label: "add.props", icon: "cube", group: "pieces", when: () => access.mayManage && hosted("props"), run: () => this.openPicker("props") },
      { id: "media", label: "add.media", icon: "image", group: "content", when: gm, run: () => this.addMenu.chooseFiles() },
      { id: "note", label: "add.note", icon: "note", group: "content", when: () => access.may("note", "create"), run: () => this.addNote(this.camera.center()) },
      { id: "label", label: "add.label", icon: "label", group: "content", when: () => this.mayAddLabel, run: () => this.addLabel(this.camera.center()) },
      {
        id: "library",
        label: "add.library",
        icon: "book",
        group: "sources",
        when: () => gm() && this.libraries.length > 0,
        run: () => this.addFromLibrary(this.camera.center()),
      },
      // "New <subtype>" for each subtype of the game's system the user may create (SPEC §5.5).
      ...(this.host.docs?.creatable ?? []).map((item) => ({
        id: `doc:${item.type}/${item.subtype}`,
        label: "docs.new",
        text: t("docs.new", { name: this._docTitle(item) }),
        icon: "book",
        group: "documents",
        when: () => this.mayCreateDocuments(),
        run: () => void this.createDocument(item),
      })),
    ];
  }

  /** Whether the "New …" entries of documents show: on a table with docs, writable, online. */
  mayCreateDocuments() {
    return !this.access.readOnly && this.host.capabilities.has("docs") && typeof this.sync.request === "function";
  }

  /**
   * What a subtype is called: its title in the page's language, else in English, else its name.
   * @param {import("./types.js").CreatableType} item
   */
  _docTitle(item) {
    const lang = this.host.i18n?.lang || "en";
    return item.title[lang] || item.title[lang.split("-")[0]] || item.title.en || item.subtype;
  }

  /**
   * Create a document of `item`'s subtype (`doc.create`) and open its sheet. The server gives it
   * the subtype's starting data; a refusal shows in the HUD.
   * @param {import("./types.js").CreatableType} item
   */
  async createDocument(item) {
    if (!this.mayCreateDocuments()) return;
    const doc = { system: item.system, type: item.type, subtype: item.subtype, name: t("docs.newName", { name: this._docTitle(item) }), data: {} };
    /** @type {Record<string, any> | null} */
    let reply = null;
    try {
      reply = await /** @type {any} */ (this.sync).request({ type: "doc.create", doc });
    } catch {
      reply = null;
    }
    if (reply?.type !== "doc.upserted" || typeof reply.doc?.id !== "string") {
      const reason = typeof reply?.message === "string" && reply.message ? reply.message : t("docs.noAnswer");
      this.hud.notify(t("docs.createFailed", { reason }), "error");
      return;
    }
    this.openSheetRef(sourceRef("docs", reply.doc.type, reply.doc.id), typeof reply.doc.name === "string" ? reply.doc.name : "");
  }

  /**
   * Open the library picker to add around a world position (GM). The server moves what an entry
   * adds next to the existing content where that spot is taken.
   * @param {{x: number, y: number}} at
   */
  addFromLibrary(at) {
    if (this.access.mayManage) this.libraryPicker.open(at);
  }

  /**
   * Move the camera smoothly so the box is in view, zooming out only if it doesn't fit, and in
   * only up to `minScale` (a box that would be too small to make out).
   * @param {{x: number, y: number, width: number, height: number}} box  world coordinates
   * @param {number} [minScale]
   */
  glideTo(box, minScale = 0) {
    const camera = this.camera;
    const rect = camera.rect;
    if (!rect.width || !rect.height) return;
    const margin = 80;
    const fit = Math.min((rect.width - margin * 2) / box.width, (rect.height - margin * 2) / box.height);
    const scale = Math.max(0.05, Math.min(Math.max(camera.scale, minScale), fit));
    const target = {
      scale,
      x: rect.width / 2 - (box.x + box.width / 2) * scale,
      y: rect.height / 2 - (box.y + box.height / 2) * scale,
    };
    const start = { scale: camera.scale, x: camera.x, y: camera.y };
    const duration = motionReduced() ? 0 : 600;
    const begin = performance.now();
    // While gliding, "Bring players' view here" sends where the glide ends, not the half-way view.
    const glide = {
      x: -target.x / scale,
      y: -target.y / scale,
      width: rect.width / scale,
      height: rect.height / scale,
    };
    this._glideTarget = glide;
    const step = (/** @type {number} */ now) => {
      const p = duration ? Math.min(1, (now - begin) / duration) : 1;
      const e = p < 0.5 ? 2 * p * p : 1 - (-2 * p + 2) ** 2 / 2;
      // Interpolate the scale logarithmically, so zooming feels even.
      camera.scale = start.scale * (target.scale / start.scale) ** e;
      camera._targetScale = camera.scale;
      camera.x = start.x + (target.x - start.x) * e;
      camera.y = start.y + (target.y - start.y) * e;
      camera.apply();
      if (p < 1) requestAnimationFrame(step);
      else if (this._glideTarget === glide) this._glideTarget = null;
    };
    requestAnimationFrame(step);
  }

  /**
   * Right click: the context menu of the object or the empty table (see `TableMenu.menuAt`).
   * @param {MouseEvent} event
   */
  _onContextMenu(event) {
    event.preventDefault();
    if (this.access.readOnly) return;
    // A finger held on the table opens the menu itself (`TouchTaps`); the browser's never opens.
    if (/** @type {PointerEvent} */ (event).pointerType === "touch" || this.touch.touching) return;
    // Touch browsers send a contextmenu after a long press, which opened the menu already.
    if (performance.now() - this.taps.longPressAt < 1500) return;
    this._openMenu(this._objectAt(event), event.clientX, event.clientY);
  }

  /**
   * Open the context menu of `object` (or the empty table) at a spot.
   * @param {TableObject | null | undefined} object
   * @param {number} clientX
   * @param {number} clientY
   * @param {{pointerId?: number}} [options]  see `ContextMenu.open`
   * @returns {boolean} whether there was a menu to open
   */
  _openMenu(object, clientX, clientY, options) {
    const menu = this.tableMenu.menuAt(object, clientX, clientY);
    if (!menu) return false;
    if (menu.select) this.selection.set(menu.select);
    this.menu.open(clientX, clientY, menu.items, options);
    return true;
  }

  /** @returns {TableObject[]} */
  _selectedObjects() {
    return [...this.selection.ids].map((id) => this.store.get(id)).filter(/** @returns {o is TableObject} */ (o) => !!o);
  }

  /**
   * The object under a pointer event, if any.
   * @param {MouseEvent} event
   * @returns {TableObject | undefined}
   */
  _objectAt(event) {
    const element = /** @type {HTMLElement | null} */ (
      /** @type {Element} */ (event.target).closest("[data-object-id]")
    );
    return element ? this.store.get(element.dataset.objectId || "") : undefined;
  }

  /** The HUD's box selection switch; on a read-only table nothing is selected. */
  _showSelectionMode() {
    this.hud.setSelectionMode(this.selection.mode);
  }

  /** @param {import("./types.js").DiceRoll} roll */
  _onDiceRolled(roll) {
    this.diceLog?.addLive(roll);
    hooks.emit("dice.rolled", () => frozenCopy(roll));
    // On a phone the panel of the rolling character covers the dice: it steps aside meanwhile.
    const restore = this.characterPanel?.stepAsideFor(roll) || null;
    this.dice
      .roll(roll)
      .catch((error) => console.error("table: dice roll failed", error))
      .finally(() => restore?.());
  }

  /**
   * Ctrl+C with selected objects puts their ids on the clipboard (not inside text fields, nor
   * over a text selection). A player copies only the measures they may move.
   * @param {ClipboardEvent} event
   */
  _onCopy(event) {
    if (isEditable(event.target) || hasTextSelection() || !event.clipboardData || !this.store.table) return;
    const ids = this._copyableIds([...this.selection.ids]);
    if (!ids.length) return;
    const text = JSON.stringify({ taflor_table: this.store.table.id, ids });
    event.clipboardData.setData("text/plain", text);
    event.clipboardData.setData(OBJECTS_MIME, text);
    event.preventDefault();
  }

  /**
   * Paste objects copied on this table, centred on `at`; the copies become the selection. The
   * same payload pasted again at the same spot cascades.
   * @param {string} text  the clipboard's text
   * @param {{x: number, y: number}} at
   * @returns {boolean} whether the text was copied objects of this table
   */
  _pasteObjects(text, at) {
    if (this.access.readOnly) return true;
    const payload = readCopiedObjects(text);
    if (!payload || !this.store.table || String(payload.table) !== String(this.store.table.id)) return false;
    // A tool in the middle of something (the pen while drawing or editing a path) keeps it.
    if (this.tools.busy()) return true;
    const ids = this._copyableIds(payload.ids);
    if (!ids.length) return true;
    const last = this._lastPaste;
    const count = last && last.text === text && Math.hypot(last.at.x - at.x, last.at.y - at.y) < 1 ? last.count + 1 : 0;
    this._lastPaste = { text, at, count };
    this.sync
      .duplicate(ids, at.x + count * PASTE_CASCADE, at.y + count * PASTE_CASCADE)
      .then((copies) => this._selectWhenAdded(copies))
      .catch((error) => this.hud.notify(error instanceof Error ? error.message : String(error), "error"));
    return true;
  }

  /**
   * The ids the local user may copy (`Access.mayCopy`), in order. Objects that are gone are
   * skipped.
   * @param {string[]} ids
   */
  _copyableIds(ids) {
    return ids
      .filter((id) => {
        const object = this.store.get(id);
        return !!object && this.access.mayCopy(object);
      })
      .slice(0, MAX_COPY);
  }

  /**
   * Select objects once they are all in the store: the server may answer a paste before the
   * copies' broadcasts arrive.
   * @param {string[]} ids
   */
  _selectWhenAdded(ids) {
    if (!ids.length) return;
    const present = () => ids.every((id) => this.store.get(id));
    if (present()) {
      this.selection.set(ids);
      return;
    }
    const stop = () => {
      window.clearTimeout(timer);
      off();
    };
    const timer = window.setTimeout(stop, 5000);
    const off = this.store.on("added", () => {
      if (!present()) return;
      stop();
      this.selection.set(ids);
    });
  }

  /** @param {KeyboardEvent} event */
  _onKeyDown(event) {
    // A modal layer owns its keys, including Backspace and Escape; none may delete the
    // selection or run a table shortcut behind it.
    if (this._modalOpen()) return;
    if (event.key === "Shift") {
      this._setKeyPanFast(true);
      this.taps.setShift(true);
    }
    if (isEditable(event.target)) return;
    // The tools' keys in chain order, then Escape's chain (`_mountTools`).
    this.tools.keyDown(event);
  }

  /**
   * The pan keys: the arrows and WASD/HJKL pan while held (Shift: faster), Space pans with a
   * press while held.
   * @param {KeyboardEvent} event
   * @returns {boolean} whether the key ends the chain
   */
  _panKey(event) {
    if (event.code in KEY_PAN_DIRECTIONS) {
      // Menus, pickers and tabs move their focus with the arrows themselves; panels scroll.
      if (event.ctrlKey || event.metaKey || event.altKey || event.defaultPrevented || event.isComposing) return true;
      // Chrome on the table read with the focus on it (the GM info card) pans like the map (its
      // text scrolls by wheel, finger and PageUp/PageDown).
      const onCard = [...this.chrome].some((part) => part.keysPass?.(event.target) === true);
      if (!onCard && (usesArrowKeys(event.target) || insideScrollable(event.target, this.viewport))) return true;
      event.preventDefault();
      this._setKeyPanFast(event.shiftKey);
      this._setPanKey(event.code, true);
      return true;
    }
    // Space activates a focused button (HUD, menus); elsewhere it pans while held.
    if (event.code !== "Space") return false;
    if (!event.repeat && !isActivatable(event.target)) {
      event.preventDefault();
      this._setSpace(true);
    }
    return true;
  }

  /**
   * Whether a modal layer is open (`ui.modals`, a modal tool): the marker picker, a private
   * portrait, a dialog.
   */
  _modalOpen() {
    return this.mounts.modalOpen() || this.tools.modalOpen();
  }

  /**
   * Whether a key went to the table: nothing focused, or the viewport and what lies on it. The
   * overlay's controls (path and measure bars, the token toggle, portrait button and step
   * arrows) keep their keys, like the panels' controls, and Delete with the focus on the GM info
   * card (read beside the map) deletes nothing.
   * @param {EventTarget | null} target
   */
  _keyOnTable(target) {
    if (typeof Node === "undefined" || !(target instanceof Node)) return true;
    if (target === document.body || target === this.root) return true;
    return this.viewport.contains(target) && !this.overlay.contains(target) && ![...this.chrome].some((part) => part.element.contains(/** @type {Node} */ (target)));
  }

  /** @param {boolean} held */
  _setSpace(held) {
    this._spaceHeld = held;
    this.viewport.classList.toggle("is-space-held", held);
  }

  /**
   * A pan key is pressed or released: the camera pans while any is held, diagonally for two.
   * @param {string} code  `event.code`, a key of `KEY_PAN_DIRECTIONS`
   * @param {boolean} held
   */
  _setPanKey(code, held) {
    if (held === this._panKeysHeld.has(code)) return;
    if (held) this._panKeysHeld.add(code);
    else this._panKeysHeld.delete(code);
    this._updateKeyPan();
  }

  /** @param {boolean} fast */
  _setKeyPanFast(fast) {
    if (fast === this._keyPanFast) return;
    this._keyPanFast = fast;
    if (this._panKeysHeld.size) this._updateKeyPan();
  }

  /** Release all pan keys, e.g. when the window loses focus and misses their keyup. */
  _stopKeyPan() {
    this._panKeysHeld.clear();
    this._updateKeyPan();
  }

  _updateKeyPan() {
    let dx = 0;
    let dy = 0;
    for (const code of this._panKeysHeld) {
      const [x, y] = KEY_PAN_DIRECTIONS[/** @type {keyof typeof KEY_PAN_DIRECTIONS} */ (code)];
      dx += x;
      dy += y;
    }
    const length = Math.hypot(dx, dy);
    const speed = (this._keyPanFast ? KEY_PAN_FAST : KEY_PAN_SPEED) / (length || 1);
    this.camera.setKeyPan(-dx * speed, -dy * speed);
  }

  /** Draw every token's frame again (`tokenLooks` changed). */
  _refreshFrames() {
    for (const object of this.store.all()) {
      if (object instanceof TokenObject) object.renderContent();
    }
  }

  /** Draw every map's fog of war again: the skin changed the colours it paints with. */
  /**
   * The skin's defaults (SPEC §7.6): its frame on the tokens of whoever chose none, its pattern on
   * a cloth whose pattern nobody set. They follow the skin as it comes and goes.
   */
  _applySkinDefaults() {
    const defaults = this.skin.applied?.defaults ?? {};
    setSkinPattern(defaults.pattern);
    tokenLooks.setSkinFrame(defaults.frame);
    if (this.store?.table) this._applyTable(this.store.table);
  }

  _refreshFog() {
    for (const object of this.store?.all() ?? []) {
      if (object instanceof ImageObject) object.redrawFog();
    }
  }

  /** Draw every image's frame again (the `imageFrames` registry changed). */
  _refreshImageFrames() {
    for (const object of this.store.all()) {
      if (object instanceof ImageObject) object.redrawFrame();
    }
  }

  /**
   * Draw the markers again that keep no colour of their own: they show their creator's, which
   * may have changed (`looks`). Only `--marker-color` changes, the art stays.
   */
  _refreshMarkers() {
    for (const object of this.store.all()) {
      if (object.kind === MARKER_KIND && object.data.data?.color == null) object.renderContent();
    }
  }

  /**
   * Show the user's new frame on their tokens before the server's `looks` confirms it: the GM's
   * goes on the GM's tokens, a player's on their characters'. The GM's tokens wear one frame for
   * everyone, their owner's (`looks.gm_id`: the campaign's creator, on a master plot's table the
   * plot's): another game master there chooses a frame without changing these tokens.
   * @param {import("./objects/tokenFrames.js").TokenFrame} frame
   */
  _showOwnFrame(frame) {
    const looks = {
      gm: tokenLooks.gm,
      gm_id: tokenLooks.gmId,
      frames: Object.fromEntries(tokenLooks.frames),
      // Chosen now: the own frame is no longer the skin's.
      frames_unset: [...tokenLooks.unset].filter((id) => id !== this.store.me.user_id),
    };
    const me = this.store.me.user_id;
    if (this.access.isGm) {
      if (tokenLooks.gmId !== null && tokenLooks.gmId !== me) return;
      looks.gm = frame;
    } else if (me != null) looks.frames[me] = frame;
    tokenLooks.set(looks);
  }

  /** @param {number} factor */
  _zoomStep(factor) {
    const rect = this.camera.rect;
    this.camera.zoomAt(factor, rect.width / 2, rect.height / 2);
  }
}

/**
 * A short id for a new saved view, unique among the user's views.
 * @param {import("./types.js").SavedView[]} views
 */
function newViewId(views) {
  const taken = new Set(views.map((view) => view.id));
  let id = "";
  while (!id || taken.has(id)) id = Math.random().toString(36).slice(2, 10).padEnd(8, "0");
  return id;
}

/**
 * Axis aligned world bounds of an object, including its rotation.
 * @param {TableObject} object
 */
function worldBounds(object) {
  return rotatedBounds(object.data);
}

/** @param {EventTarget | null} target */
function isActivatable(target) {
  return target instanceof Element && !!target.closest("button, a[href], [role='menuitem']");
}

/**
 * Whether the target is in a widget that moves its focus with the arrow keys.
 * @param {EventTarget | null} target
 */
function usesArrowKeys(target) {
  return (
    target instanceof Element &&
    !!target.closest(ARROW_KEY_ROLES.map((role) => `[role='${role}']`).join(", "))
  );
}

/** Roles of widgets that move their focus with the arrow keys, so these keys don't pan there. */
const ARROW_KEY_ROLES = ["menu", "menubar", "tablist", "radiogroup", "listbox", "grid", "tree", "slider", "dialog", "alertdialog"];

/** Whether the user selected text on the page (a copy then copies that text). */
function hasTextSelection() {
  const selection = window.getSelection();
  return !!selection && !selection.isCollapsed && selection.toString().trim() !== "";
}

/**
 * The table and object ids of a clipboard text written by `_onCopy`, or null.
 * @param {string} text
 * @returns {{table: number | string, ids: string[]} | null}
 */
function readCopiedObjects(text) {
  if (!text.startsWith("{")) return null;
  try {
    const json = JSON.parse(text);
    if (json && json.taflor_table != null && Array.isArray(json.ids)) {
      return { table: json.taflor_table, ids: json.ids.map(String) };
    }
  } catch {
    // Some other text.
  }
  return null;
}

/** @param {EventTarget | null} target */
function isEditable(target) {
  return (
    target instanceof HTMLElement &&
    (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName))
  );
}

/**
 * The look an object's change feeds (`rememberedLooks.js`): a text label's look is kept apart
 * from the papers', so "Note" never makes a label and "Text" never a paper.
 * @param {{kind: string, data: {data: Record<string, any>}}} object
 */
function lookKind(object) {
  return object.kind === "note" && isLabel(object.data.data) ? "label" : object.kind;
}

/**
 * The CSS font of a note's text when the browser has not loaded it yet, else "".
 * @param {NoteObject} object
 */
function noteFont(object) {
  /** @type {HTMLElement | null} */
  const text = object.content.querySelector(".table-note__text");
  if (!text?.isConnected || !document.fonts) return "";
  const font = getComputedStyle(text).font;
  try {
    return font && !document.fonts.check(font) ? font : "";
  } catch {
    // Not a font the browser can check: measure as it is.
    return "";
  }
}

/**
 * The world rectangle around objects (their rotated bounds).
 * @param {TableObject[]} objects  at least one
 * @returns {{x: number, y: number, width: number, height: number}}
 */
function boundsOf(objects) {
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const object of objects) {
    const box = worldBounds(object);
    minX = Math.min(minX, box.minX);
    minY = Math.min(minY, box.minY);
    maxX = Math.max(maxX, box.maxX);
    maxY = Math.max(maxY, box.maxY);
  }
  return { x: minX, y: minY, width: maxX - minX, height: maxY - minY };
}
