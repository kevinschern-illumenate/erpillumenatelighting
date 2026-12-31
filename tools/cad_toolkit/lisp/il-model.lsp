;;; il-model.lsp -- ilLumenate CAD toolkit: the drawing model, hints, ILCHECK rules, the ilq/2
;;; package and the import receipt. Pure: the AutoCAD commands collect the model from entities
;;; (il-commands.lsp) and CI runs everything here against the shared fixtures.
;;;
;;; Model: an association list with "drawing", "rooms", "cabinets", "runs", "styles", "psus",
;;; "wires", "controls", "zones", "groups", "others", "overrides", "fixture_types" and "fixtures" (see
;;; Fixture types below). A run is an association list ("id" "handle" "fixture_type"
;;; "room" "location" "style" "vertices" "closed" "breaks" "spans" "start_feed" "lead_in" "jumper_in"
;;; "feed_method" "feed_handles" "cabinet" "psu_hint" "notes" "line_key" "configured_name"
;;; "config_hash" "copies" "label" "layout" ...). Styles are catalog style objects (IL-OBJ) with an "id". Runs
;;; and rooms carry the layout that owns them (DXF group 410; nil reads as model space). A group is an
;;; association list ("id" "handle" "fixture_type" "room" "location" "runs" "include" "allocation"
;;; "override" "notes" "line_key" "configured_name" "config_hash" "part_number" "layout"): runs quoted as
;;; one multi-run group line; "include" is "0" when supplies are excluded.

(setq *il-package-schema* "ilq/2")
(setq *il-length-tolerance* 0.05)

(defun il-model-style (model id / found)
  (foreach style (il-get "styles" model)
    (if (and (null found) (= (il-j style "id") id)) (setq found style))
  )
  found
)

;; --- Geometry and hints -----------------------------------------------------------------------

;; ((segments . (path-result ...)) (length_in . total) (min_arc_radius_in . r))
;; ((segments . (path-result ...)) (length_in . total) (min_arc_radius_in . r)). Each segment is a lit
;; piece of the run with "jumper" (a jumper follows it) and "jumper_in" (its length when known).
(defun il-run-geometry (run / results total smallest result)
  (setq total 0.0)
  (foreach piece (il-run-pieces (il-get "vertices" run) (il-get "closed" run) (il-get "breaks" run) (il-get "spans" run) (il-get "jumper_in" run))
    (setq result (append (il-path-length (car piece) nil) (list (cons "jumper" (cadr piece)) (cons "jumper_in" (caddr piece)))))
    (setq results (cons result results) total (+ total (il-get "length_in" result)))
    (if (il-get "min_arc_radius_in" result)
      (setq smallest (if smallest (min smallest (il-get "min_arc_radius_in" result)) (il-get "min_arc_radius_in" result)))
    )
  )
  (list (cons "segments" (reverse results)) (cons "length_in" (il-round-py total 4)) (cons "min_arc_radius_in" smallest))
)

;; What the run tag and the live readout show: drawn and snapped length, watts, % of max run, splits.
;; A linear fixture builds to its lit tape plus endcaps and leader (il-linear-lit); its watts, max run
;; and splits come from the lit tape, as the configurator works them out.
(defun il-run-hint (run style catalog / geometry variant snapped lit cut free split watts linear)
  (setq geometry (il-run-geometry run) variant (if style (il-style-variant catalog style)))
  (setq snapped 0.0)
  (if variant
    (progn
      (setq cut (il-j variant "cut_mm") free (il-true-p (il-j variant "free_cut")))
      (if (il-true-p (il-j variant "linear"))
        (setq linear (il-linear-lit (mapcar '(lambda (segment) (il-get "length_in" segment)) (il-get "segments" geometry))
                                    (il-j variant "endcap_in") (il-j variant "leader_in") cut free)
              snapped (il-get "build_in" linear)
              lit (il-get "lit_in" linear))
        (progn
          (foreach segment (il-get "segments" geometry)
            (setq snapped (+ snapped (il-get "mfg_in" (il-cut-snap (il-get "length_in" segment) cut free))))
          )
          (setq lit snapped)
        )
      )
      ;; A multi-strip linear tape gives w_per_ft for the whole fixture and w_per_ft_circuit for what one
      ;; leader carries; the 85 W split caps the circuit (cad_subset.split_w_per_ft).
      (setq split (il-run-split lit (if (il-j variant "w_per_ft_circuit") (il-j variant "w_per_ft_circuit")
                                        (il-j variant "w_per_ft"))
                                cut free (il-j variant "max_run_vd_ft") (il-j variant "max_run_override_ft")))
      (setq watts (if (il-j variant "w_per_ft") (il-run-watts lit (il-j variant "w_per_ft"))))
    )
    (setq snapped (il-get "length_in" geometry))
  )
  (list
    (cons "length_in" (il-get "length_in" geometry))
    (cons "snapped_in" (il-round-py snapped 2))
    (cons "lit_in" (if linear (il-round-py lit 2)))
    (cons "segments" (length (il-get "segments" geometry)))
    (cons "min_arc_radius_in" (il-get "min_arc_radius_in" geometry))
    (cons "watts" watts)
    (cons "max_run_ft" (il-get "max_run_ft" split))
    (cons "pct_of_max" (il-get "pct_of_max" split))
    (cons "runs_count" (if split (il-get "runs_count" split) 1))
    (cons "runs_in" (il-get "runs_in" split))
    (cons "variant" variant)
  )
)

;; "120.25 in (10'-0 1/4\") 44.1 W 54% max" for the readout and the run tag.
(defun il-hint-text (hint / text)
  (setq text (strcat (il-num->str (il-get "snapped_in" hint) 2) " in"))
  (if (il-get "watts" hint) (setq text (strcat text "  " (il-num->str (il-get "watts" hint) 1) " W")))
  (if (il-get "pct_of_max" hint) (setq text (strcat text "  " (il-num->str (il-get "pct_of_max" hint) 0) "% max")))
  (if (> (il-get "runs_count" hint) 1) (setq text (strcat text "  splits x" (itoa (il-get "runs_count" hint)))))
  text
)

;; --- ILCHECK (geometry checks; the engine and the configurators check the rest on import) -------

(defun il-issue (code ref severity text)
  (list (cons "code" code) (cons "ref" ref) (cons "severity" severity) (cons "text" text))
)

(defun il-overridden-p (issue overrides / found)
  (foreach override overrides
    (if (and (= (il-get "code" override) (il-get "code" issue)) (= (il-get "ref" override) (il-get "ref" issue)))
      (setq found T)
    )
  )
  found
)

(defun il-psu-runs (model psu-id / found)
  (foreach psu (il-get "psus" model)
    (if (= (il-get "id" psu) psu-id) (setq found (il-get "runs" psu)))
  )
  found
)

(defun il-run-fed-p (model run-id / fed group)
  (setq group (il-run-group model run-id))
  (foreach psu (il-get "psus" model)
    (if (member run-id (il-get "runs" psu)) (setq fed T))
  )
  (foreach wire (il-get "wires" model)
    (if (or (= (il-get "to" wire) run-id) (= (il-get "from" wire) run-id)) (setq fed T))
    ;; A wire into a group's tag feeds every run of the group.
    (if (and group (or (= (il-get "to" wire) (il-get "id" group)) (= (il-get "from" wire) (il-get "id" group))))
      (setq fed T)
    )
  )
  fed
)

;; --- Groups -----------------------------------------------------------------------------------

(setq *il-group-families* '("Linear Fixture" "LED Tape" "COB Tape" "LED Neon"))
(setq *il-max-group-members* 12)

;; How to split runs with WEIGHTS (their copies, in order) into groups of at most LIMIT: the number of runs
;; in each group, in order, as even as the weights allow (16 runs of 1 give (8 8), 26 give (9 9 8)). The
;; fewest groups that fit; a run is never cut. nil when one run alone is over LIMIT.
(defun il-split-sizes (weights limit / parts sizes)
  (if (and weights (not (vl-some '(lambda (w) (> w limit)) weights)))
    (progn
      (setq parts (max 1 (/ (+ (apply '+ weights) limit -1) limit)))
      (while (not (setq sizes (il-split-try weights limit parts))) (setq parts (1+ parts)))
      sizes
    )
  )
)

;; WEIGHTS in PARTS consecutive groups of at most LIMIT, each filled up to an even share of what is left
;; (always at least one run); nil when they do not fit.
(defun il-split-try (weights limit parts / remaining cap sum count sizes)
  (setq remaining (apply '+ weights))
  (while (and weights (> parts 0))
    (setq cap (min limit (/ (+ remaining parts -1) parts)) sum (car weights) count 1 weights (cdr weights))
    (while (and weights (<= (+ sum (car weights)) cap))
      (setq sum (+ sum (car weights)) count (1+ count) weights (cdr weights))
    )
    (setq sizes (cons count sizes) remaining (- remaining sum) parts (1- parts))
  )
  (if (null weights) (reverse sizes))
)

;; ITEMS cut into consecutive lists of SIZES.
(defun il-cut (items sizes / result part)
  (foreach size sizes
    (setq part nil)
    (repeat size (setq part (cons (car items) part) items (cdr items)))
    (setq result (cons (reverse part) result))
  )
  (reverse result)
)

;; The group that lists RUN-ID, or nil.
(defun il-run-group (model run-id / found)
  (foreach group (il-get "groups" model)
    (if (and (null found) (member run-id (il-get "runs" group))) (setq found group))
  )
  found
)

;; Identical runs stacked on a run's drawn path (1 when not stacked).
(defun il-run-copies (run / copies)
  (setq copies (il-get "copies" run))
  (if (and (numberp copies) (> copies 1)) (fix copies) 1)
)

;; A run's load times its stacked copies: every copy is fed.
(defun il-copies-load (watts run)
  (if (> (il-run-copies run) 1) (* watts (il-run-copies run)) watts)
)

(defun il-group-include-p (group) (/= (il-str (il-get "include" group)) "0"))

;; Strings in TEXTS without repeats, sorted.
(defun il-unique-sorted (texts / result)
  (foreach text texts
    (if (not (member text result)) (setq result (cons text result)))
  )
  (vl-sort result '<)
)

;; Model rules for groups (ref: the group id), then stacked runs in no group (ref: the run id).
(defun il-check-groups (model / issues seen runs members count style styles family types rooms feeds group-id)
  (foreach group (il-get "groups" model)
    (setq group-id (il-get "id" group) members nil)
    (foreach run-id (il-get "runs" group)
      (setq runs (vl-remove-if-not '(lambda (run) (= (il-get "id" run) run-id)) (il-get "runs" model)))
      (cond
        ((null runs) (il-add "GROUP_UNKNOWN_RUN" group-id "error" (strcat "Run " (il-str run-id) " is not in the drawing")))
        ((member run-id seen) (il-add "GROUP_RUN_IN_TWO_GROUPS" group-id "error" (strcat "Run " run-id " is already in another group")))
      )
      (if runs (setq members (append members (list (car runs)))))
      (setq seen (cons run-id seen))
    )
    (if (null members)
      (il-add "GROUP_EMPTY" group-id "error" "The group has no runs; add runs with ILGROUP")
      (progn
        (setq count 0 styles nil)
        (foreach run members (setq count (+ count (il-run-copies run))))
        (if (> count *il-max-group-members*)
          (il-add "GROUP_TOO_MANY" group-id "error"
            (strcat (itoa count) " runs, copies included; a group holds at most " (itoa *il-max-group-members*) ". ILGROUP Split divides it evenly"))
        )
        (foreach run members
          (setq style (il-model-style model (il-get "style" run)))
          (setq style (if style (il-package-style style)))
          (if (not (member style styles)) (setq styles (cons style styles)))
        )
        (if (> (length styles) 1)
          (il-add "GROUP_MIXED_STYLE" group-id "error" "Runs in a group need one style; apply one with ILSTYLE")
        )
        (setq family (il-j (il-model-style model (il-get "style" (car members))) "family"))
        (if (not (member family *il-group-families*))
          (il-add "GROUP_FAMILY" group-id "error" (strcat (il-str family) " runs cannot be grouped"))
        )
        (setq types (il-unique-sorted (vl-remove (il-str (il-get "fixture_type" group))
                                                 (mapcar '(lambda (run) (il-str (il-get "fixture_type" run))) members))))
        (if types
          (il-add "GROUP_MIXED_TYPE" group-id "error"
            (strcat "Runs of Type " (il-join types ", ") " in a group of Type " (il-str (il-get "fixture_type" group))))
        )
        (setq rooms (il-unique-sorted (vl-remove-if '(lambda (room) (or (null room) (= room "")))
                                                    (cons (il-get "room" group) (mapcar '(lambda (run) (il-get "room" run)) members)))))
        (if (> (length rooms) 1)
          (il-add "GROUP_MIXED_ROOM" group-id "error" (strcat "Runs in rooms " (il-join rooms ", ") "; a group is in one room"))
        )
        (setq feeds (il-unique-sorted (mapcar '(lambda (run) (if (il-get "feed_method" run) (il-get "feed_method" run) "end")) members)))
        (if (> (length feeds) 1)
          (il-add "GROUP_MIXED_FEED" group-id "warning"
            (strcat "Runs fed " (il-join feeds ", ") "; the System Designer uses one feed method for the group"))
        )
      )
    )
  )
  (foreach run (il-get "runs" model)
    (if (and (> (il-run-copies run) 1) (not (member (il-get "id" run) seen)))
      (il-add "COPIES_NOT_IN_GROUP" (il-get "id" run) "error" "A stacked run must be in a group; run ILUPDATE")
    )
  )
  (reverse issues)
)

;; Adds to the ISSUES list of the il-check call running (AutoLISP variables are dynamically scoped).
(defun il-add (code ref severity text)
  (setq issues (cons (il-issue code ref severity text) issues))
)

;; The length hints of run ID (cut snap, over the max run with an end feed), added like il-add.
(defun il-add-hint-issues (run id hint)
  (if (> (abs (- (il-get "length_in" hint) (il-get "snapped_in" hint))) *il-length-tolerance*)
    (il-add "CUT_SNAP" id "info"
      (strcat "Builds " (il-num->str (il-get "snapped_in" hint) 2) " in for "
              (il-num->str (il-get "length_in" hint) 2) " in drawn (cut increment)"))
  )
  (if (and (> (il-get "runs_count" hint) 1) (= (il-get "feed_method" run) "end"))
    (il-add "TAPE_RUN_TOO_LONG" id "warning"
      (strcat "Over the " (il-num->str (il-get "max_run_ft" hint) 1) " ft max run; the build splits into "
              (itoa (il-get "runs_count" hint)) " runs. Choose double-end or center feed, or accept the split"))
  )
)

;; Every issue in the drawing: ((code ref severity text) ...). TODAY is "YYYY-MM-DD".
(defun il-check (model catalog today / issues ids id run style template profile hint variant gone kit-tape tape-status limit
                                       stale ends tape-width loads driver over)
  (if (null catalog)
    (il-add "CATALOG_MISSING" "drawing" "error" "Load the CAD catalog (ILCATALOG) before checking")
  )
  (if (and catalog (setq stale (il-catalog-stale catalog today)))
    (il-add "CATALOG_STALE" "drawing" "warning" stale)
  )
  (if (and catalog (setq stale (il-toolkit-outdated catalog)))
    (il-add "TOOLKIT_OUTDATED" "drawing" "warning" stale)
  )
  (if (not (il-true-p (il-bool (il-get "scale_verified" (il-get "drawing" model)))))
    (il-add "SCALE_UNVERIFIED" "drawing" "warning" "Calibrate the underlay scale with ILSCALE")
  )
  (foreach run (il-get "runs" model)
    (setq id (il-get "id" run))
    (cond
      ((or (null id) (= id "")) (il-add "RUN_MISSING_ID" (il-get "handle" run) "error" "Run has no ID; run ILUPDATE"))
      ((member id ids) (il-add "RUN_DUPLICATE_ID" id "error" (strcat "Two runs are tagged " id "; run ILUPDATE to renumber copies")))
      (T (setq ids (cons id ids)))
    )
    (if (or (null (il-get "fixture_type" run)) (= (il-get "fixture_type" run) ""))
      (il-add "RUN_MISSING_TYPE" (if id id (il-get "handle" run)) "error" "Run has no schedule Type")
    )
    (if (null (il-get "room" run)) (il-add "RUN_NO_ROOM" id "warning" "Run is not in a room (ILROOM)"))
    (if (null (il-get "segments" (il-run-geometry run)))
      (il-add "RUN_NO_TAPE" id "error" "The whole run is marked as jumper span; take a span off with ILJUMPER")
    )
    (if (and (il-get "spans" run) (not (il-get "closed" run))
             (or (member 0 (il-get "spans" run)) (member (- (length (il-get "vertices" run)) 2) (il-get "spans" run))))
      (il-add "JUMPER_SPAN_AT_END" id "warning" "A jumper span at the run's end joins nothing and is left out; trim it, or count it in the lead (ILFEED)")
    )
    (setq style (il-model-style model (il-get "style" run)))
    (cond
      ((null style) (il-add "RUN_NO_STYLE" id "error" "Run has no style (ILSTYLE)"))
      ;; A custom style has no template, bend radius, profile or tape width to check: only its own
      ;; numbers' length hints, and a note that the import maps or prices it.
      ((il-custom-p style)
        (il-add "CUSTOM_STYLE" id "info" (il-custom-issue-text style))
        (il-add-hint-issues run id (il-run-hint run style catalog))
      )
      ((and catalog (null (setq template (il-cat-template catalog (il-j style "family") (il-j style "template")))))
        (il-add "TEMPLATE_DISCONTINUED" id "error" (strcat (il-j style "template") " is not in the current catalog"))
      )
      ((and catalog (= (il-j style "family") "Extrusion Kit")
            (null (il-cat-template catalog (il-j (il-j style "tape") "family") (il-j (il-j style "tape") "template"))))
        (il-add "TEMPLATE_DISCONTINUED" id "error" (strcat (il-j (il-j style "tape") "template") " is not in the current catalog"))
      )
      (catalog
        (setq hint (il-run-hint run style catalog) variant (il-get "variant" hint))
        (il-add-hint-issues run id hint)
        (if (and variant (il-j variant "min_bend_radius_in") (il-get "min_arc_radius_in" hint)
                 (< (il-get "min_arc_radius_in" hint) (il-j variant "min_bend_radius_in")))
          (il-add "BEND_RADIUS" id "error"
            (strcat "Arc radius " (il-num->str (il-get "min_arc_radius_in" hint) 2) " in is under the tape's "
                    (il-num->str (il-j variant "min_bend_radius_in") 2) " in minimum"))
        )
        (setq profile (il-style-profile catalog style))
        (if (and profile (il-get "min_arc_radius_in" hint) (not (il-true-p (il-j profile "curve_capable"))))
          (il-add "PROFILE_NOT_CURVE_CAPABLE" id "error" (strcat (il-j profile "code") " cannot follow a curve"))
        )
        (setq tape-width (if variant (il-j variant "width_in")))
        (if (and profile tape-width (il-j profile "width_in") (> tape-width (il-j profile "width_in")))
          (il-add "TAPE_WIDER_THAN_PROFILE" id "error"
            (strcat "Tape is " (il-num->str tape-width 3) " in wide; " (il-j profile "code") " fits "
                    (il-num->str (il-j profile "width_in") 3) " in"))
        )
        ;; Kits: chosen options the kit still offers, a tape it lists, and a profile rated for the watts.
        (if (= (il-j style "family") "Extrusion Kit")
          (progn
            (if (setq gone (il-kit-gone template (il-j style "selections")))
              (il-add "KIT_OPTION_GONE" id "error"
                (strcat (il-str (il-j style "template")) " no longer offers " (il-join gone ", ") "; choose again with ILSTYLE"))
            )
            (setq kit-tape (il-j style "tape") tape-status (il-kit-tape-status template kit-tape))
            (cond
              ((= tape-status "not_listed")
                (il-add "KIT_TAPE_NOT_LISTED" id "warning"
                  (strcat (il-str (il-j kit-tape "template")) " is not listed as compatible with " (il-str (il-j style "template")))))
              ((= tape-status "unverified")
                (il-add "KIT_TAPE_UNVERIFIED" id "info"
                  (strcat (il-str (il-j style "template")) " lists no compatible tapes; check that "
                          (il-str (il-j kit-tape "template")) " fits")))
            )
          )
        )
        (if (setq limit (il-length-limit template (mapcar '(lambda (piece) (il-get "length_in" piece))
                                                           (il-get "segments" (il-run-geometry run)))))
          (il-add (car limit) id "warning" (cadr limit))
        )
        (if (and profile variant (il-j variant "w_per_ft") (il-j profile "max_w_per_ft")
                 (> (il-j variant "w_per_ft") (il-j profile "max_w_per_ft")))
          (il-add "PROFILE_OVER_WATTS" id "warning"
            (strcat "Tape is " (il-num->str (il-j variant "w_per_ft") 2) " W/ft; " (il-j profile "code")
                    " is rated for " (il-num->str (il-j profile "max_w_per_ft") 2) " W/ft"))
        )
      )
    )
    (if (and id (not (il-run-fed-p model id)) (null (il-get "cabinet" run)))
      (il-add "RUN_UNCONNECTED" id "warning" "Run has no supply location (ILCONNECT or ILWIRE)")
    )
  )
  (setq ends (append ids (mapcar '(lambda (x) (il-get "id" x)) (il-get "psus" model))
                     (mapcar '(lambda (x) (il-get "id" x)) (il-get "controls" model))
                     (mapcar '(lambda (x) (il-get "id" x)) (il-get "cabinets" model))
                     (mapcar '(lambda (x) (il-get "id" x)) (il-get "fixtures" model))))
  (foreach wire (il-get "wires" model)
    (foreach end (list (il-get "from" wire) (il-get "to" wire))
      (if (not (member end ends)) (il-add "WIRE_UNKNOWN_END" (il-get "id" wire) "error" (strcat "Wire end " (il-str end) " is not a run, PSU or cabinet")))
    )
  )
  ;; Provisional PSU load (the designer sizes and assigns; this is only the tag's hint).
  (foreach psu (il-get "psus" model)
    (setq driver nil)
    (if (and catalog (il-get "item_code" psu))
      (foreach item (il-items (il-j catalog "drivers"))
        (if (= (il-j item "code") (il-get "item_code" psu)) (setq driver item))
      )
    )
    (if (and driver (il-j driver "rated_w"))
      (progn
        (setq loads nil)
        (foreach run (il-get "runs" model)
          (if (member (il-get "id" run) (il-get "runs" psu))
            (progn
              (setq hint (il-run-hint run (il-model-style model (il-get "style" run)) catalog))
              (if (il-get "watts" hint) (setq loads (cons (il-copies-load (il-get "watts" hint) run) loads)))
            )
          )
        )
        (setq over (il-psu-load loads (il-j driver "rated_w") (il-j driver "usable_load_factor")))
        (if (il-get "over" over)
          (il-add "PSU_OVERLOAD" (il-get "id" psu) "warning"
            (strcat (il-num->str (il-get "total_w" over) 1) " W on " (il-num->str (il-get "usable_w" over) 1)
                    " W usable; the System Designer will reassign outputs"))
        )
      )
    )
  )
  (append (reverse issues) (il-check-controls model catalog) (il-check-groups model) (il-check-fixtures model))
)

;; (errors warnings): issues an override covers do not count.
(defun il-issue-counts (issues overrides / errors warnings)
  (setq errors 0 warnings 0)
  (foreach issue issues
    (if (not (il-overridden-p issue overrides))
      (cond
        ((= (il-get "severity" issue) "error") (setq errors (1+ errors)))
        ((= (il-get "severity" issue) "warning") (setq warnings (1+ warnings)))
      )
    )
  )
  (list errors warnings)
)

;; --- Sheets -------------------------------------------------------------------------------------

;; A CadId for a layout name (^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$): other characters become one "-",
;; leading and trailing punctuation goes, at most 40 characters. Model space (nil) is "Model".
(defun il-sheet-slug (layout / text index char code out)
  (setq text (if (and layout (/= (il-trim layout) "")) (il-trim layout) "Model") index 1 out "")
  (while (<= index (strlen text))
    (setq char (substr text index 1) code (ascii char) index (1+ index))
    (cond
      ((or (< 47 code 58) (< 64 code 91) (< 96 code 123) (member char '("." "_" "-"))) (setq out (strcat out char)))
      ((and (/= out "") (/= (substr out (strlen out) 1) "-")) (setq out (strcat out "-")))
    )
  )
  (while (and (/= out "") (member (substr out 1 1) '("." "_" "-"))) (setq out (substr out 2)))
  (setq out (vl-string-right-trim "._-" (substr out 1 40)))
  (if (= out "") "Sheet" out)
)

;; SLUG made unique among USED ids: "Level-1", then "Level-1-2", "Level-1-3" (kept within 40 characters).
(defun il-unique-slug (slug used) (il-unique-id slug used 40))

;; The layout a run or room is on: its "layout", model space when it has none.
(defun il-item-layout (item / layout)
  (setq layout (il-get "layout" item))
  (if (and layout (/= (il-trim layout) "")) layout "Model")
)

;; The model's sheets: one per layout that owns a run or a fixture, in the order the runs (then the
;; fixtures) first use them, as ((("layout" . name) ("id" . cad-id) ("label" . name)) ...).
(defun il-model-sheets (model / sheets layout ids id)
  (foreach run (append (il-get "runs" model) (il-get "fixtures" model))
    (setq layout (il-item-layout run))
    (if (null (il-sheet-for sheets layout))
      (setq id (il-unique-slug (il-sheet-slug layout) ids) ids (cons id ids)
            sheets (append sheets (list (list (cons "layout" layout) (cons "id" id) (cons "label" (substr layout 1 120))))))
    )
  )
  sheets
)

;; The sheet id of LAYOUT among SHEETS (nil when no run is on it).
(defun il-sheet-for (sheets layout / found)
  (foreach sheet sheets
    (if (and (null found) (= (il-get "layout" sheet) layout)) (setq found (il-get "id" sheet)))
  )
  found
)

;; How far the sheets' scale can be trusted: ILSCALE calibrated it ("verified"), or only the drawing's
;; units say it ("declared"; an AutoCAD drawing always has units).
(defun il-scale-status (drawing)
  (if (il-true-p (il-bool (il-get "scale_verified" drawing))) "verified" "declared")
)

(defun il-package-sheets (sheets drawing / status)
  (setq status (il-scale-status drawing))
  (il-arr (mapcar '(lambda (sheet)
                     (il-obj (list (cons "id" (il-get "id" sheet)) (cons "label" (il-get "label" sheet))
                                   (cons "scale" (il-obj (list (cons "status" status) (cons "unit" "in")))))))
                  sheets))
)

;; --- ilq/2 package ----------------------------------------------------------------------------

(defun il-opt (key value pairs)
  (if (and value (/= value "")) (append pairs (list (cons key value))) pairs)
)

;; A custom style's definition as the package carries it: il-custom-style's, so a hand-edited or old
;; stored definition is cleaned the same way (the code is the style's template).
(defun il-package-custom (style)
  (il-j (il-custom-style (il-str (il-j style "template")) (cdr (il-j style "custom"))) "custom")
)

(defun il-package-style (style / pairs tape)
  (setq pairs nil)
  (if (il-custom-p style)
    (setq style (il-obj (list (cons "family" "Custom") (cons "template" (il-j style "template"))
                              (cons "custom" (il-package-custom style)))))
  )
  (if (or (il-starts-with (il-str (il-j style "id")) "preset:") (il-j style "preset_name"))
    (setq pairs (list (cons "preset" (il-style-label style))))
  )
  (setq pairs (append pairs (list (cons "family" (il-j style "family")) (cons "template" (il-j style "template"))
                                  (cons "selections" (if (il-j style "selections") (il-j style "selections") (il-obj nil))))))
  (if (il-j style "segments") (setq pairs (append pairs (list (cons "segments" (il-j style "segments"))))))
  (if (setq tape (il-j style "tape"))
    (setq pairs (append pairs (list (cons "tape" (il-obj (list (cons "family" (il-j tape "family"))
                                                               (cons "template" (il-j tape "template"))
                                                               (cons "selections" (if (il-j tape "selections") (il-j tape "selections") (il-obj nil))))))))))
  (if (il-j style "custom") (setq pairs (append pairs (list (cons "custom" (il-j style "custom"))))))
  (il-obj pairs)
)

(defun il-package-segments (run / geometry results index count pairs)
  (setq geometry (il-run-geometry run) results (il-get "segments" geometry) index 0 count (length results))
  (mapcar
    '(lambda (segment / pairs)
       (setq pairs (list (cons "path_length_in" (il-get "length_in" segment))))
       (if (= index 0)
         (setq pairs (il-opt "start_feed" (il-get "start_feed" run) pairs)
               pairs (if (il-get "lead_in" run) (append pairs (list (cons "lead_length_in" (il-get "lead_in" run)))) pairs))
       )
       (setq pairs (append pairs (list (cons "end_type" (if (and (< index (1- count)) (il-get "jumper" segment)) "JUMPER" "ENDCAP")))))
       (if (and (< index (1- count)) (il-get "jumper" segment) (il-get "jumper_in" segment))
         (setq pairs (append pairs (list (cons "jumper_length_in" (il-get "jumper_in" segment)))))
       )
       (if (il-get "min_arc_radius_in" segment)
         (setq pairs (append pairs (list (cons "min_arc_radius_in" (il-get "min_arc_radius_in" segment)))))
       )
       (setq index (1+ index))
       (il-obj pairs)
     )
    results
  )
)

;; SHEETS: il-model-sheets of MODEL.
(defun il-package-run (model run sheets / pairs erp)
  (setq pairs (list (cons "id" (il-get "id" run)) (cons "handle" (il-get "handle" run)) (cons "identity" "xdata")))
  (setq pairs (il-opt "sheet" (il-sheet-for sheets (il-item-layout run)) pairs))
  (setq pairs (il-opt "room" (il-get "room" run) pairs))
  (setq pairs (append pairs (list (cons "fixture_type" (il-get "fixture_type" run)))))
  (setq pairs (il-opt "location" (il-get "location" run) pairs))
  (setq pairs (append pairs
    (list
      (cons "style" (il-package-style (il-model-style model (il-get "style" run))))
      (cons "segments" (il-arr (il-package-segments run)))
      (cons "feed" (il-obj (list (cons "method" (if (il-get "feed_method" run) (il-get "feed_method" run) "end"))
                                 (cons "point_handles" (il-arr (il-get "feed_handles" run))))))
    )))
  (setq pairs (il-opt "cabinet" (il-get "cabinet" run) pairs))
  (setq pairs (il-opt "psu_hint" (il-get "psu_hint" run) pairs))
  (setq pairs (il-opt "notes" (il-get "notes" run) pairs))
  (if (> (il-run-copies run) 1) (setq pairs (append pairs (list (cons "copies" (il-run-copies run))))))
  (setq pairs (il-opt "label" (il-get "label" run) pairs))
  (setq erp (il-opt "line_key" (il-get "line_key" run) nil))
  (setq erp (il-opt "configured_name" (il-get "configured_name" run) erp))
  (setq erp (il-opt "config_hash" (il-get "config_hash" run) erp))
  (il-obj (append pairs (list (cons "erp" (il-obj erp)))))
)

;; A group as the package lists it: its runs, Type, room and power policy.
(defun il-package-group (group sheets / pairs erp power)
  (setq pairs (list (cons "id" (il-get "id" group)) (cons "handle" (il-get "handle" group))
                    (cons "fixture_type" (il-get "fixture_type" group))))
  (setq pairs (il-opt "room" (il-get "room" group) pairs))
  (setq pairs (il-opt "sheet" (il-sheet-for sheets (il-item-layout group)) pairs))
  (setq pairs (il-opt "location" (il-get "location" group) pairs))
  (setq power (list (cons "include_supplies" (il-bool (il-group-include-p group)))
                    (cons "allocation" (if (= (il-get "allocation" group) "per_run") "per_run" "grouped"))))
  (if (and (numberp (il-get "override" group)) (> (il-get "override" group) 0))
    (setq power (append power (list (cons "override_max_run_ft" (il-get "override" group)))))
  )
  (setq pairs (append pairs (list (cons "runs" (il-arr (il-get "runs" group))) (cons "power" (il-obj power)))))
  (setq pairs (il-opt "notes" (il-get "notes" group) pairs))
  (setq erp (il-opt "line_key" (il-get "line_key" group) nil))
  (setq erp (il-opt "configured_name" (il-get "configured_name" group) erp))
  (setq erp (il-opt "config_hash" (il-get "config_hash" group) erp))
  (il-obj (append pairs (list (cons "erp" (il-obj erp)))))
)

;; The ilq/2 package for MODEL. ISSUES are il-check's result; PLATFORM names the AutoCAD product.
;; Each layout with runs or fixtures is a sheet; runs, fixtures and rooms name theirs (a room only when
;; its layout has runs or fixtures).
(defun il-package (model catalog issues platform / drawing counts overrides sheets)
  (setq drawing (il-get "drawing" model) overrides (il-get "overrides" model) sheets (il-model-sheets model))
  (setq counts (il-issue-counts issues overrides))
  (il-obj
    (append
    (list
      (cons "schema" *il-package-schema*)
      (cons "toolkit" (il-obj (list (cons "version" *il-version*) (cons "platform" platform))))
      (cons "source" (il-obj (list (cons "tool" "autocad") (cons "version" *il-version*) (cons "platform" platform)
                                   (cons "input" "ilq"))))
      (cons "sheets" (il-package-sheets sheets drawing))
      (cons "catalog" (il-obj (list (cons "snapshot_hash" (il-j catalog "snapshot_hash"))
                                    (cons "hash" (il-j catalog "hash"))
                                    (cons "generated_at" (il-str (il-j catalog "generated_at"))))))
      (cons "target" (il-obj (list (cons "schedule" (il-str (il-get "schedule" drawing)))
                                   (cons "schedule_version" (if (il-get "schedule_version" drawing) (il-get "schedule_version" drawing) 0))
                                   (cons "project" (il-str (il-get "project" drawing))))))
      (cons "drawing" (il-obj (list (cons "file" (il-get "file" drawing))
                                    (cons "rev" (if (il-get "rev" drawing) (il-get "rev" drawing) 0))
                                    (cons "hash" (il-get "hash" drawing))
                                    (cons "units" "in")
                                    (cons "scale_verified" (il-bool (il-get "scale_verified" drawing))))))
      (cons "rooms" (il-arr (mapcar '(lambda (room)
                                       (il-obj (il-opt "sheet" (il-sheet-for sheets (il-item-layout room))
                                                 (list (cons "id" (il-get "id" room)) (cons "name" (il-get "name" room))
                                                       (cons "level" (il-str (il-get "level" room)))
                                                       (cons "env" (if (il-get "env" room) (il-get "env" room) "dry-concealed"))))))
                                    (il-get "rooms" model))))
      (cons "cabinets" (il-arr (mapcar '(lambda (cabinet)
                                          (il-obj (il-opt "room" (il-get "room" cabinet)
                                                    (list (cons "id" (il-get "id" cabinet))
                                                          (cons "location_rating" (if (il-get "location_rating" cabinet) (il-get "location_rating" cabinet) "Dry"))
                                                          (cons "access_note" (il-str (il-get "access_note" cabinet)))))))
                                       (il-get "cabinets" model))))
      (cons "runs" (il-arr (mapcar '(lambda (run) (il-package-run model run sheets)) (il-get "runs" model))))
      (cons "psus" (il-arr (mapcar '(lambda (psu)
                                      (il-obj (il-opt "item_code" (il-get "item_code" psu)
                                                (il-opt "cabinet" (il-get "cabinet" psu)
                                                  (list (cons "id" (il-get "id" psu))
                                                        (cons "runs" (il-arr (il-get "runs" psu))))))))
                                   (il-get "psus" model))))
      (cons "wire_paths" (il-arr (mapcar '(lambda (wire)
                                            (il-obj (list (cons "id" (il-get "id" wire)) (cons "from" (il-get "from" wire))
                                                          (cons "to" (il-get "to" wire)) (cons "kind" (il-get "kind" wire))
                                                          (cons "path_length_in" (il-get "length_in" wire)))))
                                         (il-get "wires" model))))
      (cons "check" (il-obj (list (cons "errors" (car counts)) (cons "warnings" (cadr counts))
                                  (cons "overrides" (il-arr (mapcar '(lambda (o)
                                                                       (il-obj (list (cons "code" (il-get "code" o)) (cons "ref" (il-get "ref" o))
                                                                                     (cons "note" (il-get "note" o)))))
                                                                    overrides))))))
      (cons "controls" (il-package-controls model))
      (cons "zones" (il-package-zones model))
      (cons "other_lines" (il-arr (il-get "others" model)))
    )
    ;; Drawings without groups keep the 0.5.x package (and content hash); without fixtures, the 0.8.x one.
    (if (il-get "groups" model)
      (list (cons "groups" (il-arr (mapcar '(lambda (group) (il-package-group group sheets)) (il-get "groups" model)))))
    )
    (il-package-fixture-parts model sheets)
    )
  )
)

;; What the drawing's content hash covers: the package without who wrote it, when, the drawing's
;; file, scale and check state, the catalog, or the sheets (layout names and scale status are not what
;; was drawn, and leaving them out keeps hashes from 0.4.x toolkits stable).
(defun il-package-content (package / strip)
  (setq strip '(("runs" "sheet" "identity") ("rooms" "sheet") ("fixtures" "sheet")))
  (il-obj
    (mapcar
      '(lambda (pair)
         (if (assoc (car pair) strip)
           (cons (car pair)
                 (il-arr (mapcar '(lambda (item)
                                    (il-obj (vl-remove-if '(lambda (field) (member (car field) (cdr (assoc (car pair) strip)))) (cdr item))))
                                 (il-items (cdr pair)))))
           pair
         )
       )
      (vl-remove-if '(lambda (pair) (member (car pair) '("toolkit" "source" "drawing" "check" "catalog" "sheets"))) (cdr package))
    )
  )
)

;; The drawing's content hash: what was drawn, not when or by whom.
(defun il-model-hash (model catalog)
  (il-sha256 (il-json-text (il-package-content (il-package model catalog nil "hash"))))
)

;; --- Receipt (ilq-receipt/1) ------------------------------------------------------------------

;; ((run-id . receipt-run-object) ...) from a receipt the portal wrote.
(defun il-receipt-index (receipt)
  (if (= (il-j receipt "schema") "ilq-receipt/1")
    (mapcar '(lambda (run) (cons (il-j run "id") run)) (il-items (il-j receipt "runs")))
  )
)

;; ((control-id . line-key) ...) from a receipt (controls in v1).
(defun il-receipt-controls (receipt)
  (if (= (il-j receipt "schema") "ilq-receipt/1")
    (mapcar '(lambda (pair) (cons (car pair) (cdr pair))) (cdr (il-j receipt "controls")))
  )
)

;; The drawing's STYLES as a style file (ilstyles/1) the portal's Resources page uploads as presets:
;; each catalog style as the package writes it (il-package-style) with its label and drawing code.
;; Custom styles are left out: they have no template to build a preset from.
(defun il-styles-export (styles drawing / items pairs)
  (foreach style styles
    (if (not (il-custom-p style))
      (progn
        (setq pairs (cdr (il-package-style style)))
        (setq pairs (append (list (cons "label" (il-style-label style)))
                            (if (il-j style "code") (list (cons "code" (il-j style "code"))))
                            pairs))
        (setq items (cons (il-obj pairs) items))
      )
    )
  )
  (il-obj (list (cons "schema" "ilstyles/1")
                (cons "toolkit" (il-obj (list (cons "version" *il-version*))))
                (cons "drawing" (il-str drawing))
                (cons "styles" (il-arr (reverse items)))))
)

;; ((run-id . saved-style-object) ...): the drawn styles the import saved as presets, by each run drawn in
;; them (the receipt's "styles": runs, preset, label, cad_code).
(defun il-receipt-styles (receipt / result)
  (if (= (il-j receipt "schema") "ilq-receipt/1")
    (foreach entry (il-items (il-j receipt "styles"))
      (foreach run-id (il-items (il-j entry "runs"))
        (setq result (cons (cons run-id entry) result))
      )
    )
  )
  (reverse result)
)

;; STYLE marked with the preset the import saved it as: its name, label and drawing code. The style
;; keeps its id (the runs keep pointing at it); the package then names the preset.
(defun il-style-with-preset (style entry)
  (setq style (il-jset style "preset_name" (il-j entry "preset")))
  (if (il-j entry "label") (setq style (il-jset style "label" (il-j entry "label"))))
  (if (il-j entry "cad_code") (setq style (il-jset style "code" (il-j entry "cad_code"))))
  style
)

;; ((group-id . receipt-group-object) ...) from a receipt (multi-run groups).
(defun il-receipt-groups (receipt)
  (if (= (il-j receipt "schema") "ilq-receipt/1")
    (mapcar '(lambda (group) (cons (il-j group "id") group)) (il-items (il-j receipt "groups")))
  )
)

;; The group with the receipt's ERP keys and group part number stamped on it.
(defun il-group-with-receipt (group index / entry)
  (if (setq entry (cdr (assoc (il-get "id" group) index)))
    (foreach key '("line_key" "configured_name" "config_hash" "part_number")
      (setq group (il-put key (il-j entry key) group))
    )
  )
  group
)

;; The run with the receipt's ERP keys, part number and server length stamped on it.
(defun il-run-with-receipt (run index / entry)
  (if (setq entry (cdr (assoc (il-get "id" run) index)))
    (progn
      (foreach key '("line_key" "configured_name" "config_hash" "part_number")
        (setq run (il-put key (il-j entry key) run))
      )
      (il-put "server_in" (il-j entry "server_length_in") run)
    )
    run
  )
)

;; --- Fixture types (0.9.0) ----------------------------------------------------------------------
;;
;; Another manufacturer's fixture drawn as a block (ILTYPE): one schedule line whose count is drawn.
;; Model: "fixture_types" are the types' definitions as JSON objects (IL-OBJ, the ilq fixture type keys
;; plus the toolkit's own "cleared", "stamped", "unit_scale" and "show_tag"; "symbol" when the block has
;; plain geometry), sorted by code; "fixtures" are association lists ("id" "type" "handle" "room"
;; "layout" "at" (x y) "rotation" (degrees) "label" "mount" "aim" "circuit" "zone" "note"), sorted by id.
;; ILCHECK adds "type_conflicts" (codes two carriers claim with different data) and "nested_fixtures"
;; ((("block" . name) ("type" . code)) ...). A package's fixture_types and fixtures read straight into
;; this shape (from_python_json of a type, to_alist of a fixture).

;; The ilq fixture type keys, in the order the package writes them ("symbol" follows).
(setq *il-type-keys*
  '("code" "description" "base" "library" "size_rule" "line_key" "spec_sheet_url" "manufacturer_name"
    "fixture_model_number" "trim_info" "housing_model_number" "driver_model_number" "lamp_info" "other_finish"
    "dimming_protocol" "input_voltage" "watts_each" "input_voltage_v" "voltage_class" "third_party_drive"
    "third_party_ma" "third_party_dimming" "notes"))

;; The schedule line's product fields (what ILTYPE asks and a variant may change).
(setq *il-type-product-keys*
  '("description" "manufacturer_name" "fixture_model_number" "trim_info" "housing_model_number"
    "driver_model_number" "lamp_info" "other_finish" "dimming_protocol" "input_voltage" "watts_each"
    "input_voltage_v" "voltage_class" "third_party_drive" "third_party_ma" "third_party_dimming"
    "spec_sheet_url" "notes"))

;; Fields "-" may clear (the package writes them as null so the import clears them too).
(setq *il-type-clearable*
  '("description" "spec_sheet_url" "trim_info" "housing_model_number" "driver_model_number" "lamp_info"
    "other_finish" "dimming_protocol" "input_voltage" "watts_each" "input_voltage_v" "voltage_class"
    "third_party_drive" "third_party_ma" "third_party_dimming" "notes"))

;; Placement details of a fixture instance and their longest text.
(setq *il-fixture-details* '(("label" 60) ("mount" 60) ("aim" 60) ("circuit" 60) ("zone" 60) ("note" 250)))

;; The portal's dealer-data rules (system_design/dealer_data.py).
(setq *il-type-volts* '(12 24 48 120 208 240 277) *il-type-max-watts* 2000 *il-type-max-ma* 10000)

(defun il-jdrop (obj key) (il-obj (il-drop key (cdr obj))))

(defun il-blank-p (value) (or (null value) (and (= (type value) 'STR) (= (il-trim value) ""))))

;; A schedule Type as the portal compares it: trimmed, upper case.
(defun il-code-key (code) (strcase (il-trim (il-str code))))

;; True for a fixture type code: ^[A-Z0-9][A-Z0-9-]{0,19}$.
(defun il-type-code-p (text / index char ok)
  (setq ok (and (= (type text) 'STR) (<= 1 (strlen text) 20)) index 1)
  (while (and ok (<= index (strlen text)))
    (setq char (ascii (substr text index 1)))
    (if (not (or (< 47 char 58) (< 64 char 91) (and (> index 1) (= char 45)))) (setq ok nil))
    (setq index (1+ index))
  )
  ok
)

;; "Low Voltage" at 48 V or less, else "Line Voltage".
(defun il-voltage-class (volts) (if (<= volts 48) "Low Voltage" "Line Voltage"))

(defun il-type-volts-p (volts) (and (numberp volts) (vl-some '(lambda (v) (= v volts)) *il-type-volts*)))

;; True for a spec sheet link the package can carry: http(s)://, no spaces, at most 500 characters.
(defun il-url-p (text)
  (and (= (type text) 'STR) (<= (strlen text) 500) (not (vl-string-search " " text))
       (or (and (il-starts-with (strcase text T) "http://") (> (strlen text) 7))
           (and (il-starts-with (strcase text T) "https://") (> (strlen text) 8))))
)

;; TEXT in pieces of at most SIZE characters (an XData string holds 255).
(defun il-chunks (text size / index result)
  (setq index 1)
  (while (<= index (strlen text))
    (setq result (cons (substr text index size) result) index (+ index size))
  )
  (reverse result)
)

;; "FX-0001" for 1.
(defun il-fixture-id (number / text)
  (setq text (itoa number))
  (while (< (strlen text) 4) (setq text (strcat "0" text)))
  (strcat "FX-" text)
)

;; The first free fixture number at or after FROM among USED ids.
(defun il-next-fixture-number (used from)
  (if (or (null from) (< from 1)) (setq from 1))
  (while (member (il-fixture-id from) used) (setq from (1+ from)))
  from
)

;; Who holds schedule Type CODE in MODEL: ("a run" "a group" "an other line" "a fixture type"), each once.
(defun il-code-holders (model code / key result)
  (setq key (il-code-key code))
  (if (vl-some '(lambda (run) (= (il-code-key (il-get "fixture_type" run)) key)) (il-get "runs" model))
    (setq result (cons "a run" result)))
  (if (vl-some '(lambda (group) (= (il-code-key (il-get "fixture_type" group)) key)) (il-get "groups" model))
    (setq result (cons "a group" result)))
  (if (vl-some '(lambda (other) (= (il-code-key (il-j other "fixture_type")) key)) (il-get "others" model))
    (setq result (cons "an other line" result)))
  (if (vl-some '(lambda (defn) (= (il-code-key (il-j defn "code")) key)) (il-get "fixture_types" model))
    (setq result (cons "a fixture type" result)))
  (reverse result)
)

;; A free code: PREFIX then 1, 2, 3... ("F1"), or for a variant BASE-EM, BASE-EM2...
(defun il-suggest-code (model prefix / number code)
  (setq number 1 code (strcat prefix (itoa number)))
  (while (il-code-holders model code) (setq number (1+ number) code (strcat prefix (itoa number))))
  code
)

(defun il-variant-code (model base / stem number code)
  (setq stem (substr (strcat base "-EM") 1 20) number 1 code stem)
  (while (or (= code base) (il-code-holders model code) (not (il-type-code-p code)))
    (setq number (1+ number) code (strcat (substr stem 1 (- 20 (strlen (itoa number)))) (itoa number)))
  )
  code
)

;; How many instances of CODE the model has.
(defun il-type-count (model code / count)
  (setq count 0)
  (foreach fixture (il-get "fixtures" model) (if (= (il-get "type" fixture) code) (setq count (1+ count))))
  count
)

(defun il-model-type (model code / found)
  (foreach defn (il-get "fixture_types" model) (if (and (null found) (= (il-j defn "code") code)) (setq found defn)))
  found
)

;; What a type lacks for an orderable portal line: ("manufacturer" "model number").
(defun il-type-missing (defn / result)
  (if (il-blank-p (il-j defn "manufacturer_name")) (setq result (cons "manufacturer" result)))
  (if (il-blank-p (il-j defn "fixture_model_number")) (setq result (cons "model number" result)))
  (reverse result)
)

;; The portal's dealer-data rules broken by a type's values (each rule checks only a value given).
(defun il-type-dealer-problems (defn / watts volts kind drive ma result)
  (setq watts (il-number (il-j defn "watts_each")) volts (il-number (il-j defn "input_voltage_v"))
        kind (il-j defn "voltage_class") drive (il-j defn "third_party_drive") ma (il-number (il-j defn "third_party_ma")))
  (if (and watts (not (and (> watts 0) (<= watts *il-type-max-watts*))))
    (setq result (cons (strcat "Watts each must be more than 0 and at most " (itoa *il-type-max-watts*)) result)))
  (if (and volts (not (il-type-volts-p volts)))
    (setq result (cons "Input voltage must be one of 12, 24, 48, 120, 208, 240, 277 V" result)))
  (if (and volts kind (il-type-volts-p volts) (/= kind (il-voltage-class volts)))
    (setq result (cons (strcat (itoa (fix volts)) " V is " (il-voltage-class volts) ", not " (il-str kind)) result)))
  (if (and (= drive "CC") (not (and ma (> ma 0) (<= ma *il-type-max-ma*))))
    (setq result (cons "Constant-current fixtures need a drive current in mA" result)))
  (reverse result)
)

;; Model rules for fixture types (ref: the code) and their instances (ref: the fixture id).
(defun il-check-fixtures (model / issues code count holders missing problems lacks stamped codes seen)
  (setq codes (mapcar '(lambda (defn) (il-j defn "code")) (il-get "fixture_types" model)))
  (foreach defn (il-get "fixture_types" model)
    (setq code (il-j defn "code") count (il-type-count model code))
    (if (= count 0)
      (il-add "TYPE_UNUSED" code "warning"
        (strcat "Fixture type " code " has no fixtures in the drawing and is left out of the package"))
      (progn
        (if (setq holders (vl-remove "a fixture type" (il-code-holders model code)))
          (il-add "TYPE_CODE_CLASH" code "error"
            (strcat "Type " code " is used by " (il-join holders " and ") " and a fixture type; give one of them another code")))
        (if (member code (il-get "type_conflicts" model))
          (il-add "TYPE_CONFLICT" code "error"
            (strcat "Two blocks define fixture type " code " differently; keep one (ILTYPE Edit, or rename or purge the other block)")))
        (foreach field (il-type-missing defn)
          (il-add "TYPE_MISSING_FIELDS" code "error" (strcat "Fixture type " code " has no " field)))
        (if (setq problems (il-type-dealer-problems defn))
          (il-add "TYPE_DEALER_DATA" code "error" (strcat "Fixture type " code ": " (il-join problems "; "))))
        (setq lacks nil)
        (if (null (il-number (il-j defn "watts_each"))) (setq lacks (cons "watts" lacks)))
        (if (null (il-number (il-j defn "input_voltage_v"))) (setq lacks (cons "input voltage" lacks)))
        (if lacks
          (il-add "TYPE_NO_LOAD_DATA" code "info"
            (strcat "Fixture type " code " has no " (il-join (reverse lacks) " or ") "; the System Designer leaves it out of loads")))
        (setq stamped (il-number (il-j defn "stamped")))
        (if (and stamped (< count stamped))
          (il-add "FIXTURE_COUNT_DROPPED" code "warning"
            (strcat (itoa count) " " code " fixtures in the drawing; " (il-num->str stamped 0)
                    " were imported. Check none were erased by mistake, then ILQUOTE to update the count")))
      )
    )
  )
  (foreach fixture (il-get "fixtures" model)
    (cond
      ((not (member (il-get "type" fixture) codes))
        (il-add "FIXTURE_UNKNOWN_TYPE" (il-get "id" fixture) "error"
          (strcat "Fixture " (il-str (il-get "id" fixture)) " is of type " (il-str (il-get "type" fixture))
                  ", which the drawing does not define; ILAMEND Type moves it to a type")))
      ((and (il-get "rooms" model) (il-blank-p (il-get "room" fixture)))
        (il-add "FIXTURE_NO_ROOM" (il-get "id" fixture) "info"
          (strcat "Fixture " (il-str (il-get "id" fixture)) " (" (il-str (il-get "type" fixture)) ") is in no room")))
    )
  )
  (foreach nested (il-get "nested_fixtures" model)
    (if (not (member nested seen))
      (progn
        (setq seen (cons nested seen))
        (il-add "FIXTURE_NESTED" (il-get "type" nested) "info"
          (strcat "A " (il-str (il-get "type" nested)) " fixture inside block " (il-str (il-get "block" nested))
                  " is not counted; explode the block or place the fixture directly"))
      )
    )
  )
  (reverse issues)
)

;; A type as the package writes it: the ilq keys it has (a cleared field as null, a base only when that
;; type is in the package too), then its symbol. CODES: the codes in the package.
(defun il-package-fixture-type (defn codes / pairs cleared value library)
  (setq cleared (il-items (il-j defn "cleared")))
  (foreach key *il-type-keys*
    (setq value (il-j defn key))
    (cond
      ((= key "size_rule") (setq pairs (append pairs (list (cons key (if (= value "real") "real" "symbol"))))))
      ((= key "base")
        (if (and (member value codes) (/= value (il-j defn "code"))) (setq pairs (append pairs (list (cons key value))))))
      ((= key "library")
        (if (and (il-obj-p value) (not (il-blank-p (il-j value "id"))) (il-number (il-j value "version")))
          (setq library (il-obj (list (cons "id" (substr (il-trim (il-j value "id")) 1 140))
                                      (cons "version" (max 1 (fix (il-number (il-j value "version")))))))
                pairs (append pairs (list (cons key library))))))
      ((and (= key "spec_sheet_url") (not (il-url-p value)))
        (if (member key cleared) (setq pairs (append pairs (list (list key))))))
      ((il-blank-p value) (if (member key cleared) (setq pairs (append pairs (list (list key))))))
      (T (setq pairs (append pairs (list (cons key value)))))
    )
  )
  (if (il-j defn "symbol") (setq pairs (append pairs (list (cons "symbol" (il-j defn "symbol"))))))
  (il-obj pairs)
)

(defun il-package-fixture (fixture sheets / pairs at rotation)
  (setq at (il-get "at" fixture) rotation (il-number (il-get "rotation" fixture)))
  (setq pairs (list (cons "id" (il-get "id" fixture)) (cons "type" (il-get "type" fixture)) (cons "handle" (il-get "handle" fixture))))
  (setq pairs (il-opt "sheet" (il-sheet-for sheets (il-item-layout fixture)) pairs))
  (setq pairs (il-opt "room" (il-get "room" fixture) pairs))
  (setq pairs (append pairs (list (cons "at" (il-arr (list (il-round-py (float (car at)) 4) (il-round-py (float (cadr at)) 4))))
                                  (cons "rotation" (if rotation (il-round-py (float rotation) 4) 0)))))
  (foreach row *il-fixture-details*
    (setq pairs (il-opt (car row) (il-get (car row) fixture) pairs))
  )
  (il-obj pairs)
)

;; The package's fixture_types and fixtures: types with instances (sorted by code) and the instances of
;; known types (sorted by id). Nothing when the drawing has none, so older packages keep their hash.
(defun il-package-fixture-parts (model sheets / codes fixtures used)
  (setq codes (mapcar '(lambda (defn) (il-j defn "code")) (il-get "fixture_types" model)))
  (setq fixtures (vl-remove-if-not '(lambda (fixture) (member (il-get "type" fixture) codes)) (il-get "fixtures" model)))
  (setq used (vl-remove-if-not '(lambda (defn) (vl-some '(lambda (fixture) (= (il-get "type" fixture) (il-j defn "code"))) fixtures))
                               (il-get "fixture_types" model)))
  (setq used (vl-sort used '(lambda (a b) (< (il-j a "code") (il-j b "code"))))
        fixtures (vl-sort fixtures '(lambda (a b) (< (il-str (il-get "id" a)) (il-str (il-get "id" b))))))
  (setq codes (mapcar '(lambda (defn) (il-j defn "code")) used))
  (if fixtures
    (list (cons "fixture_types" (il-arr (mapcar '(lambda (defn) (il-package-fixture-type defn codes)) used)))
          (cons "fixtures" (il-arr (mapcar '(lambda (fixture) (il-package-fixture fixture sheets)) fixtures))))
  )
)

;; ((code . line-key) ...) from a receipt's fixture_types ({code: line_key}).
(defun il-receipt-types (receipt)
  (if (= (il-j receipt "schema") "ilq-receipt/1")
    (vl-remove-if '(lambda (pair) (il-blank-p (cdr pair))) (cdr (il-j receipt "fixture_types")))
  )
)

;; DEFN with the receipt's line key stamped, its cleared list emptied (the import applied it) and the
;; instance COUNT imported, which FIXTURE_COUNT_DROPPED compares the drawing with.
(defun il-type-with-receipt (defn line-key count)
  (il-jset (il-jset (il-jdrop defn "cleared") "line_key" line-key) "stamped" count)
)

;; ILOUT's fixture type schedule: TYPE, MANUFACTURER, MODEL, DESCRIPTION and the COUNT drawn.
(defun il-type-schedule-rows (model)
  (cons '("TYPE" "MANUFACTURER" "MODEL" "DESCRIPTION" "COUNT")
        (mapcar '(lambda (defn)
                   (list (il-j defn "code") (il-str (il-j defn "manufacturer_name")) (il-str (il-j defn "fixture_model_number"))
                         (il-str (il-j defn "description")) (itoa (il-type-count model (il-j defn "code")))))
                (il-get "fixture_types" model)))
)

;; --- Other lines (ILOTHER): schedule-only lines with the same fields ------------------------------

;; The other-manufacturer fields an other line carries, in the package's order.
(setq *il-other-fields*
  '("manufacturer_name" "fixture_model_number" "trim_info" "housing_model_number" "driver_model_number" "lamp_info"
    "other_finish" "dimming_protocol" "input_voltage" "watts_each" "input_voltage_v" "voltage_class" "third_party_drive"
    "third_party_ma" "third_party_dimming" "notes"))

;; What ILOTHER asks (the voltage, watts and drive prompts fill their related fields).
(setq *il-other-ask-keys*
  '("manufacturer_name" "fixture_model_number" "trim_info" "housing_model_number" "driver_model_number" "lamp_info"
    "other_finish" "dimming_protocol" "input_voltage" "watts_each" "third_party_drive" "notes"))

;; A stored other line as prompt defaults: its fields, and those stored as null as cleared.
(defun il-other-defaults (old)
  (if old
    (il-jset old "cleared" (il-arr (mapcar 'car (vl-remove-if-not '(lambda (pair) (and (member (car pair) *il-other-fields*) (null (cdr pair))))
                                                                   (cdr old)))))
    (il-obj nil)
  )
)

;; The other line stored and packaged: Type, quantity, the old line's location, then the answered fields
;; (cleared ones as null, so the import clears them).
(defun il-other-line (fixture-type qty old answers / pairs cleared value)
  (setq cleared (il-items (il-j answers "cleared")))
  (setq pairs (list (cons "fixture_type" fixture-type) (cons "qty" qty)))
  (if (il-j old "location") (setq pairs (append pairs (list (cons "location" (il-j old "location"))))))
  (foreach key *il-other-fields*
    (setq value (il-j answers key))
    (cond
      ((not (il-blank-p value)) (setq pairs (append pairs (list (cons key value)))))
      ((member key cleared) (setq pairs (append pairs (list (list key)))))
    )
  )
  (il-obj pairs)
)

;; --- Tag views (ILTAGS): which fields each plan tag shows ----------------------------------------
;; A view is text: "" Standard (the tag as the toolkit always drew it), "none" (no tag; a blank one
;; where the tag is the object itself), "full" (every field of the kind) or fields such as "type,length". The fields fill the
;; tag's attribute lines in order; with more fields than lines the first ones share line 1. The
;; Python twin is system_design/tag_views.py (parity cases: fixtures/cad/tag-view-cases.json).

;; (kind label attribute-lines fields standard-fields omit): omit T when None leaves the tag out.
(setq *il-tag-kinds*
  '(("RUN" "Runs" ("TAG" "STYLE" "LENGTH" "PART") ("id" "type" "style" "length" "part") ("id" "style" "length") T)
    ("GROUP" "Groups" ("TAG" "RUNS" "PART") ("id" "type" "runs" "part") ("id" "type" "runs") nil)
    ("CABINET" "Cabinets" ("TAG" "RATING" "ACCESS") ("id" "rating" "access") ("id" "rating") T)
    ("WIRE" "Wires" ("TAG" "LENGTH") ("id" "length") ("id" "length") T)
    ("PSU" "PSUs" ("TAG" "LOAD" "MODEL") ("id" "load" "model") ("id" "load") nil)))
(setq *il-tag-field-labels*
  '(("id" . "Tag") ("type" . "Type") ("style" . "Style") ("length" . "Length") ("part" . "Part number")
    ("runs" . "Runs") ("rating" . "Rating") ("access" . "Access") ("load" . "Load") ("model" . "Model")))

(defun il-tag-kind (kind) (assoc kind *il-tag-kinds*))
(defun il-tag-slots (kind) (nth 2 (il-tag-kind kind)))
(defun il-tag-known (kind) (nth 3 (il-tag-kind kind)))
(defun il-tag-omit-p (kind) (nth 5 (il-tag-kind kind)))

;; The canonical VIEW for KIND: "" (Standard), "none", or KIND's known fields in the given order.
(defun il-tag-normalize (kind view / text fields field)
  (setq text (strcase (il-trim (il-str view)) T))
  (cond
    ((= text "none") "none")
    ((member text '("" "standard")) "")
    ((= text "full") (il-join (il-tag-known kind) ","))
    (T
      (foreach part (il-split text ",")
        (setq field (il-trim part))
        (if (and (member field (il-tag-known kind)) (not (member field fields))) (setq fields (cons field fields)))
      )
      (il-join (reverse fields) ",")
    )
  )
)

;; The fields VIEW shows, in order (Standard's for "", none for "none").
(defun il-tag-fields (kind view)
  (setq view (il-tag-normalize kind view))
  (cond
    ((= view "none") nil)
    ((= view "") (nth 4 (il-tag-kind kind)))
    (T (il-split view ","))
  )
)

;; ((attribute . text) ...) for every line of KIND's tag: VIEW's non-empty field texts from VALUES
;; (("id" . "L1-01") ...) in order, the first ones sharing line 1 when there are more than lines.
(defun il-tag-lines (kind view values / slots texts text extra head index result)
  (setq slots (il-tag-slots kind))
  (foreach field (il-tag-fields kind view)
    (setq text (il-trim (il-str (il-get field values))))
    (if (/= text "") (setq texts (cons text texts)))
  )
  (setq texts (reverse texts))
  (if (> (length texts) (length slots))
    (progn
      (setq extra (- (length texts) (length slots)) head (il-first-n texts (1+ extra)))
      (setq texts (cons (il-join head "  ") (il-drop-n texts (1+ extra))))
    )
  )
  (setq index 0)
  (foreach slot slots
    (setq result (cons (cons slot (if (nth index texts) (nth index texts) "")) result) index (1+ index))
  )
  (reverse result)
)

;; ITEMS without their first N.
(defun il-drop-n (items n)
  (while (and items (> n 0)) (setq items (cdr items) n (1- n)))
  items
)

;; The view a tag gets: the object's own OVERRIDE (its XData "tags", nil when it has none), else its
;; schedule TYPE-CODE's rule (runs and groups; SETTINGS "tag_types"), else KIND's default (SETTINGS
;; "tag_views"), else Standard. SETTINGS is the drawing settings object.
(defun il-tag-resolve (kind override type-code settings / rule)
  (cond
    ((and override (/= (il-str override) "")) (il-tag-normalize kind override))
    ((and (member kind '("RUN" "GROUP")) type-code
          (setq rule (il-j (il-j settings "tag_types") (il-str type-code))))
      (il-tag-normalize kind rule))
    (T (il-tag-normalize kind (il-j (il-j settings "tag_views") kind)))
  )
)

;; ((label . view) ...) KIND offers: Standard, Full, Type only, Type and length, Tag only, None.
(defun il-tag-presets (kind / known result)
  (setq known (il-tag-known kind))
  (setq result (list (cons "Standard" "") (cons "Full" (il-join known ","))))
  (if (member "type" known) (setq result (append result (list (cons "Type only" "type")))))
  (if (and (member "type" known) (member "length" known)) (setq result (append result (list (cons "Type and length" "type,length")))))
  (append result (list (cons "Tag only" "id") (cons "None" "none")))
)

;; A view's name: a preset's, else "Custom: Type, Length".
(defun il-tag-label (kind view / found)
  (setq view (il-tag-normalize kind view))
  (foreach preset (il-tag-presets kind)
    (if (and (null found) (= (cdr preset) view)) (setq found (car preset)))
  )
  (if found
    found
    (strcat "Custom: " (il-join (mapcar '(lambda (field) (cdr (assoc field *il-tag-field-labels*))) (il-split view ",")) ", "))
  )
)
