;;; il-commands.lsp -- ilLumenate CAD toolkit commands (draw-to-quote plan 3.3-3.9, 4.1-4.5).
;;;
;;; AutoCAD draws the geometry; the portal builds the products. Runs are LWPOLYLINEs with XData; rooms
;;; and cabinets are closed polylines (cabinets placed before 0.6.2 are blocks); PSUs and tags are blocks. Hints (snap, % of max run, PSU load) come
;;; from il-math and are only hints: the import's server numbers win. No PSU sizing, voltage drop,
;;; stick packing or BOM math happens here. Command line only, so LT 2024+ and Mac work too.

(setq *il-style* nil *il-fixture-type* "L1")

(setq *il-env-choices*
  '("dry-concealed" "in-wall" "plenum" "riser" "raceway" "damp" "wet" "outdoor-exposed" "direct-burial"))

;; --- Catalog and styles -----------------------------------------------------------------------

(defun il-catalog (/ path)
  (if (null *il-catalog*)
    (progn
      (setq path (cond ((il-setting "catalog_path")) ((getenv "ILLUMENATE_CATALOG"))))
      (if (and path (findfile path))
        (progn
          (setq *il-catalog* (il-catalog-read path) *il-catalog-path* path)
          (il-catalog-warnings *il-catalog*)
        )
      )
    )
  )
  *il-catalog*
)

;; Print the catalog's staleness and minimum-toolkit warnings (on ILCATALOG and the first load).
(defun il-catalog-warnings (catalog)
  (if catalog
    (foreach warning (list (il-catalog-stale catalog (il-today)) (il-toolkit-outdated catalog))
      (if warning (princ (strcat "\nilLumenate: " warning ".")))
    )
  )
)

(defun il-require-catalog ()
  (if (null (il-catalog))
    (progn (princ "\nLoad the CAD catalog first: ILCATALOG.") (exit))
  )
  *il-catalog*
)

(defun il-styles () (il-items (il-fetch-json "STYLES")))

(defun il-save-style (style / styles kept)
  (foreach item (il-styles)
    (if (/= (il-j item "id") (il-j style "id")) (setq kept (cons item kept)))
  )
  (setq styles (cons style (reverse kept)))
  (il-store-json "STYLES" (il-arr styles))
  style
)

(defun il-style-by-id (id / found)
  (foreach style (il-styles) (if (= (il-j style "id") id) (setq found style)))
  found
)

;; --- ILCATALOG, ILSETUP --------------------------------------------------------------------------

(defun c:ILCATALOG (/ path catalog since updated)
  (il-begin)
  (setq path (getfiled "ilLumenate CAD catalog" (if *il-catalog-path* *il-catalog-path* "") "json" 0))
  (cond
    ((null path))
    ((null (setq catalog (il-catalog-read path)))
      (princ (strcat "\nCould not read the catalog: " (il-str *il-jr-error*))))
    (T
      (setq since (il-setting "catalog_generated_at"))
      (setq *il-catalog* catalog *il-catalog-path* path)
      (setenv "ILLUMENATE_CATALOG" path)
      (il-set-setting "catalog_path" path)
      (il-set-setting "snapshot_hash" (il-j catalog "snapshot_hash"))
      (il-set-setting "catalog_hash" (il-j catalog "hash"))
      (il-set-setting "catalog_generated_at" (il-j catalog "generated_at"))
      (princ (strcat "\nCatalog " (substr (il-str (il-j catalog "hash")) 1 8) " loaded: " (il-catalog-summary catalog) "."))
      ;; What changed since the catalog this drawing used before.
      (if (setq updated (il-catalog-updated catalog (il-str since)))
        (princ (strcat "\n" (itoa (length updated)) " templates changed since the last catalog: "
                       (il-join (if (> (length updated) 8) (append (il-first-n updated 8) '("...")) updated) ", ") "."))
      )
      (il-catalog-warnings catalog)
    )
  )
  (il-end)
)

(defun c:ILSETUP (/ schedule project size scale old-scale tb point)
  (il-begin)
  (il-assets-ensure)
  (if (/= (getvar "INSUNITS") 1)
    (princ "\nThis drawing is not in inches (INSUNITS=1). Lengths are read as inches; check the units.")
  )
  (setq schedule (il-ask "Portal schedule name (blank for none yet)" (il-str (il-setting "schedule"))))
  (setq project (il-ask "Portal project" (il-str (il-setting "project"))))
  (il-set-setting "schedule" schedule)
  (il-set-setting "project" project)
  (setq old-scale (il-symbol-scale))
  (initget 6)
  (setq scale (getreal (strcat "\nPlot scale factor for symbols (48 for 1/4\"=1'-0\") <" (il-num->str old-scale 2) ">: ")))
  (if scale
    (progn
      (il-set-setting "symbol_scale" scale)
      (if (not (equal scale old-scale 1e-9))
        (princ (strcat "\nResized " (itoa (il-rescale-symbols (/ (float scale) old-scale))) " placed symbols to the new scale."
                       " Place DMX and output tables again (ILDMX, ILOUT) if you have them."))
      )
    )
    (il-set-setting "symbol_scale" old-scale)
  )
  (if (setq size (il-choose "Title block" '("None" "ARCH-D" "ARCH-C" "ANSI-D" "ANSI-B" "ANSI-A") 1))
    (if (/= size "None")
      (progn
        (setq point (getpoint "\nTitle block lower-left corner <0,0>: "))
        (setq tb (il-insert (strcat "IL-TB-" size) (if point point '(0.0 0.0 0.0))
                            (if (il-paper-space-p) 1.0 (il-symbol-scale)) "E-ANNO-TTLB"
                   (list (cons "PROJECT" project) (cons "NUMBER" schedule) (cons "DATE" (il-today))
                         (cons "SCALE" (il-scale-text (il-symbol-scale)))
                         (cons "SHEET_TITLE" "LIGHTING PLAN") (cons "STAMP" "FOR REFERENCE"))))
        (princ (if (il-paper-space-p)
                 "\nTitle block placed full size on this layout."
                 (strcat "\nTitle block placed in model space at the plot scale (" (il-scale-text (il-symbol-scale))
                         "). On a layout tab it goes in full size.")))
      )
    )
  )
  (if (not (il-catalog)) (princ "\nNext: ILCATALOG to load the CAD catalog downloaded from the portal."))
  (princ "\nLayers and blocks are ready.")
  (il-end)
)

;; --- ILSTYLE ----------------------------------------------------------------------------------

(defun il-new-tape-style (catalog family / templates template selections label)
  (foreach item (il-items (il-j catalog "templates"))
    (if (= (il-j item "family") family) (setq templates (cons item templates)))
  )
  (if (null templates) (progn (princ (strcat "\nThe catalog has no " family " templates.")) (exit)))
  (setq template (il-pick-tape-template (reverse templates) (strcat family " template")))
  (setq selections (il-tape-selections template))
  (setq label (il-trim (il-ask "Style name" (strcat (il-j template "code") " " (il-join (mapcar 'cdr selections) " ")))))
  ;; Custom styles (no template) own their "custom:<CODE>" ids; this one must not replace one.
  (il-obj (list (cons "id" (strcat (if (il-custom-p (il-style-by-id (strcat "custom:" label))) "tape:" "custom:") label))
                (cons "label" label) (cons "family" family)
                (cons "template" (il-j template "code")) (cons "selections" (il-obj selections))))
)

;; One of ENTRIES (catalog {value, label} objects); DEFAULT is a value. A single entry is taken and
;; shown without asking. nil when there are none or the user cancels.
(defun il-choose-entry (title entries default / labels values at choice)
  (cond
    ((null entries) nil)
    ((null (cdr entries))
      (princ (strcat "\n" title ": " (il-str (il-j (car entries) "label"))))
      (car entries)
    )
    (T
      (setq labels (mapcar '(lambda (e) (il-str (il-j e "label"))) entries)
            values (mapcar '(lambda (e) (il-j e "value")) entries)
            at (vl-position default values))
      (if (setq choice (il-choose title labels (if at (1+ at) 1)))
        (nth (vl-position choice labels) entries)
      )
    )
  )
)

;; A new linear fixture style, chosen like the portal's linear configurator: template, LED package,
;; environment, CCT, lens, delivered output, mounting, finish, feed type and direction.
(defun il-new-linear-style (catalog / templates names choice template linear defaults choices entry label)
  (setq templates (vl-remove-if-not '(lambda (item) (il-j item "linear")) (il-items (il-j catalog "fixture_templates"))))
  (if (null templates)
    (progn (princ "\nThe catalog has no linear templates to configure. Download the current catalog, or pick a saved preset.") (exit))
  )
  (setq names (mapcar '(lambda (item) (strcat (il-str (il-j item "code")) "  " (il-str (il-j item "name")))) templates))
  (if (null (setq choice (il-choose "Linear fixture template" names 1))) (exit))
  (setq template (nth (vl-position choice names) templates) linear (il-j template "linear") defaults (il-j linear "defaults"))
  (foreach step (list (list "package" "LED package" "led_packages" "led_package" nil)
                      (list "environment" "Environment" "environments" "environment" "environment")
                      (list "cct" "CCT" "ccts" "cct" nil))
    (setq entry (il-choose-entry (cadr step)
                                 (il-linear-choices linear (caddr step) (cadddr step)
                                                    (il-get "package" choices) (il-get "environment" choices) (il-get "cct" choices))
                                 (if (nth 4 step) (il-j defaults (nth 4 step)))))
    (if (null entry) (exit))
    (setq choices (append choices (list (cons (car step) (il-j entry "value")))))
  )
  (setq entry (il-choose-entry "Lens"
                               (mapcar 'il-linear-lens-entry
                                       (vl-remove-if-not
                                         '(lambda (lens) (il-linear-combos linear (il-get "package" choices) (il-get "environment" choices)
                                                                           (il-get "cct" choices) (il-j lens "value")))
                                         (il-items (il-j linear "lenses"))))
                               (il-j defaults "lens")))
  (if (null entry) (exit))
  (setq choices (append choices (list (cons "lens" (il-j entry "value")))))
  (setq entry (il-choose-entry "Delivered output (after the lens)"
                               (il-linear-outputs linear (il-get "package" choices) (il-get "environment" choices)
                                                  (il-get "cct" choices) (il-get "lens" choices))
                               nil))
  (if (null entry) (exit))
  (setq choices (append choices (list (cons "output" (il-j entry "value")))))
  (foreach step '(("mounting" "Mounting" "mountings" "mounting") ("finish" "Finish" "finishes" "finish")
                  ("feed_type" "Feed type" "feed_types" "feed_type") ("feed_direction" "Feed direction" "feed_directions" nil))
    (setq entry (il-choose-entry (cadr step) (il-items (il-j linear (caddr step))) (if (cadddr step) (il-j defaults (cadddr step)))))
    (if entry (setq choices (append choices (list (cons (car step) (il-j entry "value"))))))
  )
  (setq label (il-trim (il-ask "Style name" (il-linear-style-name template choices))))
  (il-linear-style template choices label)
)

;; One of TEMPLATES (tape catalog templates) picked by code and name; exits when cancelled.
(defun il-pick-tape-template (templates title / names choice)
  (setq names (mapcar '(lambda (item) (strcat (il-str (il-j item "code")) "  " (il-str (il-j item "name")))) templates))
  (if (null (setq choice (il-choose title names 1))) (exit))
  (nth (vl-position choice names) templates)
)

;; A tape template's options, asked in catalog order with the template's defaults: (("key" . value) ...).
(defun il-tape-selections (template / selections values at value)
  (foreach option (il-items (il-j template "options"))
    (setq values (il-items (il-j option "values")) at (vl-position (il-j option "default") values))
    (setq value (il-choose (il-str (il-j option "label")) values (if at (1+ at) 1)))
    (if value (setq selections (append selections (list (cons (il-j option "key") value)))))
  )
  selections
)

;; The tape built into a kit: a compatible tape template configured here (the kit's list, default first;
;; every LED and COB template when the kit lists none), or a tape style already in the drawing or a
;; preset. Returns a tape style object (family, template, selections), or exits when cancelled.
(defun il-kit-tape (catalog template / tapes existing sources source picked)
  (setq tapes (il-kit-tapes catalog template))
  (setq existing (vl-remove-if-not '(lambda (item) (member (il-j item "family") *il-kit-tape-families*))
                                   (append (il-styles) (il-items (il-j catalog "styles")))))
  (setq sources (append (if tapes (list (if (il-true-p (il-j (il-j template "kit") "tapes_verified"))
                                          "Compatible tape template"
                                          "Tape template (this kit lists no compatible tapes)")))
                        (if existing (list "Tape style in this drawing or a preset"))))
  (if (null sources) (progn (princ "\nThe catalog has no LED or COB tape templates.") (exit)))
  (setq source (if (cdr sources) (il-choose "Tape for the kit" sources 1) (car sources)))
  (cond
    ((null source) (exit))
    ((= source "Tape style in this drawing or a preset")
      (if (null (setq picked (il-pick-style existing "Tape styles"))) (exit))
      (il-obj (list (cons "family" (il-j picked "family")) (cons "template" (il-j picked "template"))
                    (cons "selections" (il-j picked "selections"))))
    )
    (T
      (setq picked (il-pick-tape-template tapes "Tape template"))
      (il-obj (list (cons "family" (il-j picked "family")) (cons "template" (il-j picked "code"))
                    (cons "selections" (il-obj (il-tape-selections picked)))))
    )
  )
)

;; A new extrusion kit style, chosen like the portal's kit configurator: kit template, finish (its
;; profile shown), lens (its transmission shown), mounting (no-accessory methods marked), then the tape
;; that goes in it and a name. The import saves a kit line and the tape build.
;; The extrusion kit template the user picks (only kits with a full set of options). Exits with a hint when
;; the catalog has none, or when cancelled.
(defun il-pick-kit-template (catalog / templates names choice)
  (setq templates (vl-remove-if-not '(lambda (item) (il-j item "kit")) (il-items (il-j catalog "kit_templates"))))
  (if (null templates)
    (progn
      (princ (if (member "kit_options" (il-items (il-j catalog "features")))
               "\nNo extrusion kit in the catalog has a full set of options yet. Pick a saved preset, or ask ilLumenate."
               "\nThis catalog has no kit options. Download the current catalog from the portal, or pick a saved preset."))
      (exit)
    )
  )
  (setq names (mapcar '(lambda (item) (strcat (il-str (il-j item "code")) "  " (il-str (il-j item "name")))) templates))
  (if (null (setq choice (il-choose "Extrusion kit template" names 1))) (exit))
  (nth (vl-position choice names) templates)
)

(defun il-new-kit-style (catalog / template choices tape default-name label)
  (setq template (il-pick-kit-template catalog))
  (setq choices (il-ask-kit-choices template nil))
  (setq tape (il-kit-tape catalog template))
  (setq default-name (il-kit-style-name template choices tape))
  (setq label (il-trim (il-ask "Style name" default-name)))
  (il-kit-style template choices tape (if (= label "") default-name label))
)

;; A kit's finish, lens and mounting asked in turn: (("finish" . v) ("lens_appearance" . v) ("mounting_method" . v)).
;; CURRENT (a style's selections, when editing) gives each default when the kit still offers it, else the
;; kit's own default. Exits when cancelled.
(defun il-ask-kit-choices (template current / defaults choices entry)
  (setq defaults (il-j (il-j template "kit") "defaults"))
  (foreach step (list (list "finish" "Finish" "finishes" 'il-kit-finish-entry)
                      (list "lens_appearance" "Lens" "lenses" 'il-linear-lens-entry)
                      (list "mounting_method" "Mounting" "mountings" 'il-kit-mounting-entry))
    (setq entry (il-choose-entry (cadr step) (mapcar (cadddr step) (il-kit-choices template (caddr step)))
                                 (if (il-kit-entry template (caddr step) (il-j current (car step)))
                                   (il-j current (car step))
                                   (il-j defaults (car step)))))
    (if (null entry) (exit))
    (setq choices (append choices (list (cons (car step) (il-j entry "value")))))
  )
  choices
)

;; Edit a kit style of this drawing (OLD): its finish, lens and mounting again with the current ones as
;; defaults, keep or change its tape, and its name. The id stays, so its runs keep the style; a style that
;; was a saved preset is one no longer (it differs now). Exits when the catalog cannot configure the kit.
(defun il-edit-kit-style (catalog old / template choices tape label)
  (setq template (il-cat-template catalog "Extrusion Kit" (il-j old "template")))
  (if (null (il-j template "kit"))
    (progn
      (princ (strcat "\n" (il-str (il-j old "template")) " has no kit choices in this catalog. Download the current catalog, or make a new style."))
      (exit)
    )
  )
  (setq choices (il-ask-kit-choices template (il-j old "selections")))
  (setq tape (if (and (il-j old "tape")
                      (= (il-choose (strcat "Tape for the kit (now " (il-str (il-j (il-j old "tape") "template")) ")")
                                    '("Keep this tape" "Choose another tape") 1)
                         "Keep this tape"))
               (il-j old "tape")
               (il-kit-tape catalog template)))
  (setq label (il-trim (il-ask "Style name" (il-style-label old))))
  (il-kit-style-edit old template choices tape (if (= label "") (il-style-label old) label))
)

(defun il-pick-style (styles title / names choice)
  (setq names (mapcar '(lambda (style)
                         (strcat (il-style-label style) "  [" (il-style-family style)
                                 (if (il-custom-p style) (strcat " " (il-str (il-j style "template"))) "") "]"))
                      styles))
  (if (setq choice (il-choose title names 1)) (nth (vl-position choice names) styles))
)

;; --- Custom styles (no catalog template) ---

;; A number for KEY (one of *il-custom-numbers*): Enter keeps DEFAULT, "-" clears it; asks again until
;; the answer is a number in the schema's range.
(defun il-ask-custom-number (key message default / answer value done)
  (while (not done)
    (setq answer (il-trim (getstring (strcat "\n" message
                                             (if default (strcat " <" (il-num->str default 4) ">, - clears") " (Enter skips)")
                                             ": "))))
    (cond
      ((= answer "") (setq value default done T))
      ((= answer "-") (setq value nil done T))
      ((il-custom-number-ok key (setq value (il-parse-number answer))) (setq done T))
      (T (princ (strcat "\nType a number up to " (itoa (caddr (assoc key *il-custom-numbers*)))
                        (if (cadddr (assoc key *il-custom-numbers*)) "" " (more than 0)")
                        ", Enter to keep, or - to clear.")))
    )
  )
  value
)

;; Free text: Enter keeps DEFAULT, "-" clears it.
(defun il-ask-custom-text (message default / answer)
  (setq answer (il-trim (getstring T (strcat "\n" message
                                             (if (and default (/= default "")) (strcat " <" default ">, - clears") " (Enter skips)")
                                             ": "))))
  (cond ((= answer "") default) ((= answer "-") nil) (T answer))
)

(defun il-ask-custom-color (default / answer value done)
  (while (not done)
    (setq answer (il-trim (getstring (strcat "\nColour (AutoCAD colour number 1-255) <" (itoa default) ">: "))))
    (setq value (if (= answer "") default (il-parse-number answer)))
    (if (il-custom-color-ok value) (setq done T) (princ "\nType a colour number from 1 to 255."))
  )
  (fix value)
)

;; Ask for a custom style: name, what it is, colour, W/ft, voltage, cut increment, max run, part number
;; and notes (Enter skips the optional ones). OLD (a custom style) gives the answers' defaults and keeps
;; its code; a new style's code comes from its name, unique among STYLES.
(defun il-ask-custom-style (old styles / custom label family at color answers)
  (setq custom (if old (il-j old "custom")) label "")
  (while (= label "")
    (setq label (il-trim (il-ask "Style name (for example Cove 24V 4.4 W/ft)" (if old (il-custom-label old) ""))))
  )
  (setq at (vl-position (il-j custom "family") *il-custom-families*))
  (setq family (il-choose "What it is" *il-custom-families* (if at (1+ at) 1)))
  (if (null family) (setq family (if at (nth at *il-custom-families*) "LED Tape")))
  ;; The old colour stays unless it was the old family's default and the family changed.
  (setq color (il-j custom "color"))
  (if (or (not (il-custom-color-ok color))
          (and (/= family (il-j custom "family")) (= color (il-custom-default-color (il-j custom "family")))))
    (setq color (il-custom-default-color family))
  )
  (setq answers (list (cons "label" label) (cons "family" family) (cons "color" (il-ask-custom-color (fix color)))))
  (foreach row '(("w_per_ft" "Watts per foot") ("voltage_v" "Voltage (V)")
                 ("cut_in" "Cut increment in inches (none: cut anywhere)") ("max_run_ft" "Max run from one feed, in feet"))
    (setq answers (append answers (list (cons (car row) (il-ask-custom-number (car row) (cadr row) (il-j custom (car row)))))))
  )
  (setq answers (append answers (list (cons "part_number" (il-ask-custom-text "Part number" (il-j custom "part_number")))
                                      (cons "notes" (il-ask-custom-text "Option notes (CCT, CRI, finish...)" (il-j custom "notes"))))))
  (il-custom-style (if old (il-str (il-j old "template")) (il-custom-new-code label styles)) answers)
)

;; After a custom style ID changed: retag its runs and repaint the ones showing its old colour.
(defun il-refresh-style-runs (id old-color new-color / count)
  (setq count 0)
  (foreach ename (il-entities "RUN")
    (if (= (il-get "style" (il-xget ename)) id)
      (progn
        (if (and (/= old-color new-color) (equal (cdr (assoc 62 (entget ename))) old-color)) (il-color-run ename "ok"))
        (il-tag-run ename)
        (setq count (1+ count))
      )
    )
  )
  count
)

;; Ask for a run style the way ILSTYLE does (recent, preset, new tape, linear or kit, or custom), with
;; a kit's tape. Returns (style old): OLD is the style as it was when a recent style was edited, else nil.
(defun il-choose-style (catalog / source family style tape presets kits old)
  (setq source (il-choose "Run style"
                 (append (if (il-styles) '("Recent style in this drawing"))
                         '("Saved preset" "New tape or neon style" "New linear fixture style" "New extrusion kit style"
                           "Custom style (no template)"))
                 1))
  (cond
    ((= source "Recent style in this drawing")
      (setq style (il-pick-style (il-styles) "Styles in this drawing"))
      (cond
        ((and (il-custom-p style) (= (il-choose (il-style-label style) '("Use" "Edit") 1) "Edit"))
          (setq old style style (il-ask-custom-style style (il-styles)))
        )
        ((and (il-kit-editable-p style) (= (il-choose (il-style-label style) '("Use" "Edit") 1) "Edit"))
          (setq old style style (il-edit-kit-style catalog style))
        )
      )
    )
    ((= source "Custom style (no template)") (setq style (il-ask-custom-style nil (il-styles))))
    ((= source "Saved preset")
      (setq presets (il-items (il-j catalog "styles")))
      (if (null presets)
        (princ "\nNo presets in the catalog. Save presets in the portal configurator, then download the catalog again.")
        (setq style (il-pick-style presets "Presets"))
      )
    )
    ((= source "New tape or neon style")
      (setq family (il-choose "Family" '("LED Tape" "COB Tape" "LED Neon") 1))
      (if family (setq style (il-new-tape-style catalog family)))
    )
    ((= source "New linear fixture style") (setq style (il-new-linear-style catalog)))
    ((= source "New extrusion kit style") (setq style (il-new-kit-style catalog)))
  )
  (if (and style (= (il-j style "family") "Extrusion Kit") (null (il-j style "tape")))
    (progn
      (princ "\nA kit run needs the tape that goes in it.")
      (setq kits (vl-remove-if-not '(lambda (item) (il-tape-family-p (il-j item "family")))
                                   (append (il-styles) (il-items (il-j catalog "styles")))))
      (setq tape (if kits (il-pick-style kits "Tape for the kit") (il-new-tape-style catalog "LED Tape")))
      (if tape
        (progn
          (setq style (il-jset style "tape" (il-obj (list (cons "family" (il-j tape "family")) (cons "template" (il-j tape "template"))
                                                          (cons "selections" (il-j tape "selections"))))))
          (setq style (il-jset style "id" (strcat (il-j style "id") "+" (il-str (il-j tape "template")))))
        )
        (progn (princ "\nNo tape chosen; the kit style was not kept.") (setq style nil))
      )
    )
  )
  (list style old)
)

(defun c:ILSTYLE (/ catalog chosen style old)
  (il-begin)
  (setq catalog (il-require-catalog))
  (setq chosen (il-choose-style catalog) style (car chosen) old (cadr chosen))
  (if style
    (progn
      (il-save-style style)
      (setq *il-style* (il-j style "id"))
      (il-set-setting "current_style" *il-style*)
      (if old
        (princ (strcat "\n" (itoa (il-refresh-style-runs *il-style* (il-run-color "ok" old) (il-run-color "ok" style)))
                       " runs of this style updated."))
      )
      (princ (strcat "\nCurrent style: " (il-style-label style)
                     (if (il-custom-p style)
                       (strcat " [" (il-str (il-j style "template")) "]. On import it is mapped to a saved preset, or priced by Sales.")
                       "")))
    )
  )
  (il-end)
)

;; --- ILRESTYLE ---------------------------------------------------------------------------------------

;; Stamps the last import wrote for a run's build: stale once its style changes (the next ILRECEIPT
;; writes them again). The line key stays, so the next import updates the same schedule line.
(setq *il-restyle-resets* '(("configured_name") ("config_hash") ("part_number") ("server_in")))

;; The runs that share a group with ENAMES and are not among them.
(defun il-group-mates (enames / model ids found group ename)
  (setq model (il-model) ids (mapcar '(lambda (e) (il-get "id" (il-xget e))) enames))
  (foreach id ids
    (if (setq group (il-run-group model id))
      (foreach mate (il-get "runs" group)
        (if (and (not (member mate ids)) (setq ename (il-find-id "RUN" mate)) (not (member ename found)))
          (setq found (cons ename found))
        )
      )
    )
  )
  (reverse found)
)

;; Give run ENAME style STYLE in place; returns its hint.
(defun il-restyle-run (ename style / data layer hint)
  (setq data (entget ename) layer (cons 8 (il-run-layer style)))
  (entmod (if (assoc 8 data) (subst layer (assoc 8 data) data) (append data (list layer))))
  (il-xupdate ename (cons (cons "style" (il-j style "id")) *il-restyle-resets*))
  (setq hint (il-run-hint (il-run-from-entity ename) style (il-catalog)))
  (il-color-run ename (if (> (il-get "runs_count" hint) 1) "warning" "ok"))
  (il-tag-run ename)
  hint
)

;; ILRESTYLE: change the style of runs already drawn. Each run keeps its id, Type, feed, jumpers, room,
;; PSU and schedule line (the next import updates that line, as for any edit).
(defun c:ILRESTYLE (/ catalog runs mates current style grouped model changed same over hint x id answer)
  (il-begin)
  (setq catalog (il-require-catalog))
  (setq runs (il-select-runs "\nSelect the runs to restyle."))
  (if (null runs) (progn (princ "\nNo runs selected.") (exit)))
  (if (setq mates (il-group-mates runs))
    (progn
      (initget "Yes No")
      (setq answer (getkword (strcat "\n" (itoa (length mates)) " more run" (if (cdr mates) "s share" " shares")
                                     " a group with these, and a group has one style. Restyle "
                                     (if (cdr mates) "them" "it") " too? [Yes/No] <Yes>: ")))
      (if (/= answer "No") (setq runs (append runs mates)))
    )
  )
  (if (null *il-style*) (setq *il-style* (il-setting "current_style")))
  (setq current (il-style-by-id *il-style*))
  (if current
    (progn
      (initget "Current Choose")
      (setq answer (getkword (strcat "\nNew style [Current (" (il-style-label current) ")/Choose] <Current>: ")))
    )
  )
  (setq style (if (and current (/= answer "Choose")) current (car (il-choose-style catalog))))
  (if (null style) (progn (princ "\nNo style chosen; nothing changed.") (exit)))
  (setq model (il-model))
  (if (not (member (il-style-family style) *il-group-families*))
    (progn
      (setq grouped (vl-remove-if-not '(lambda (e) (il-run-group model (il-get "id" (il-xget e)))) runs))
      (if grouped
        (progn
          (princ (strcat "\n" (il-style-label style) " runs cannot be in a multi-run group; "
                         (itoa (length grouped)) " grouped run" (if (cdr grouped) "s were" " was")
                         " left as they are (ILGROUP Remove them first)."))
          (setq runs (vl-remove-if '(lambda (e) (member e grouped)) runs))
        )
      )
    )
  )
  (il-save-style style)
  (setq changed 0 same 0 over 0)
  (foreach ename runs
    (setq x (il-xget ename) id (il-get "id" x))
    (if (= (il-get "style" x) (il-j style "id"))
      (setq same (1+ same))
      (progn
        (setq hint (il-restyle-run ename style) changed (1+ changed))
        (if (> (il-get "runs_count" hint) 1) (setq over (1+ over)))
        (princ (strcat "\n" (il-str id) ": " (il-hint-text hint)))
      )
    )
  )
  (if (> changed 0) (il-update-all nil))
  (princ (strcat "\n" (itoa changed) " run" (if (= changed 1) "" "s") " restyled to " (il-style-label style)
                 (if (> same 0) (strcat "; " (itoa same) " already had it") "") "."))
  (if (> over 0)
    (princ (strcat "\n" (itoa over) " run" (if (= over 1) " is" "s are")
                   " now over this style's max run (yellow): ILFEED sets a double-end or center feed, or the build splits it.")))
  (if (> changed 0) (princ "\nRun ILCHECK for bends and fit, then ILQUOTE: the next import updates their schedule lines."))
  (il-end)
)

;; --- ILEXTR ------------------------------------------------------------------------------------------

;; The tape STYLE carries when it can go in an extrusion kit (a tape style, or the tape of a kit style) as
;; a fresh tape object (family, template, selections); nil for neon, linear fixtures, custom styles and
;; no style.
(defun il-run-kit-tape (style / tape)
  (setq tape (if style (il-style-tape style)))
  (if (and tape (member (il-j tape "family") *il-kit-tape-families*))
    (il-obj (list (cons "family" (il-j tape "family")) (cons "template" (il-j tape "template"))
                  (cons "selections" (if (il-j tape "selections") (il-j tape "selections") (il-obj nil)))))
  )
)

;; Whether kit styles A and B are the same kit: template, choices and tape.
(defun il-kit-same-p (a b)
  (and a b (equal (il-j a "template") (il-j b "template"))
       (equal (il-j a "selections") (il-j b "selections"))
       (equal (il-j a "tape") (il-j b "tape")))
)

;; The kit style for TEMPLATE, CHOICES and TAPE: one already BUILT here or in the drawing when it is the
;; same kit, else a new one named from the kit and tape. A name that another kit already uses gets a
;; number, so saving it never changes that kit's runs.
(defun il-extr-style (template choices tape built / candidate base label count taken found)
  (setq base (il-kit-style-name template choices tape) label base count 1)
  (while (null found)
    (setq candidate (il-kit-style template choices tape label) taken nil)
    (foreach other (append built (il-styles))
      (if (= (il-j other "id") (il-j candidate "id"))
        (if (il-kit-same-p other candidate) (setq found other) (setq taken T))
      )
    )
    (if (and (null found) (null taken)) (setq found candidate))
    (if (null found) (setq count (1+ count) label (strcat base " " (itoa count))))
  )
  found
)

;; ILEXTR: put the selected tape runs in an extrusion kit. Each run keeps the tape its style already has,
;; so you choose the kit, finish, lens and mounting once; runs on different tapes get one kit style each.
;; Runs keep their id, Type, feed, jumpers, room, PSU and schedule line, as in ILRESTYLE.
(defun c:ILEXTR (/ catalog runs model grouped eligible skipped template choices built style tape
                   changed same listed hint x id first)
  (il-begin)
  (setq catalog (il-require-catalog))
  (setq runs (il-select-runs "\nSelect the tape runs to put in an extrusion."))
  (if (null runs) (progn (princ "\nNo runs selected.") (exit)))
  (setq model (il-model))
  (foreach ename runs
    (setq x (il-xget ename))
    (cond
      ((il-run-group model (il-get "id" x)) (setq grouped (cons ename grouped)))
      ((il-run-kit-tape (il-style-by-id (il-get "style" x))) (setq eligible (cons ename eligible)))
      (T (setq skipped (cons ename skipped)))
    )
  )
  (setq eligible (reverse eligible))
  (if grouped
    (princ (strcat "\n" (itoa (length grouped)) " grouped run" (if (cdr grouped) "s were" " was")
                   " left as they are: an extrusion kit cannot be in a group (ILGROUP Remove them first).")))
  (if skipped
    (princ (strcat "\n" (itoa (length skipped)) " run" (if (cdr skipped) "s were" " was")
                   " left as they are: only LED or COB tape goes in an extrusion (give them a tape style first: ILRESTYLE).")))
  (if (null eligible) (progn (princ "\nNo tape runs to change.") (exit)))
  (setq template (il-pick-kit-template catalog))
  ;; The first run already in this kit gives its finish, lens and mounting as the defaults.
  (foreach ename eligible
    (setq style (il-style-by-id (il-get "style" (il-xget ename))))
    (if (and (null first) (= (il-j style "family") "Extrusion Kit") (= (il-j style "template") (il-j template "code")))
      (setq first style)
    )
  )
  (setq choices (il-ask-kit-choices template (if first (il-j first "selections"))))
  (setq changed 0 same 0)
  (foreach ename eligible
    (setq x (il-xget ename) id (il-get "id" x))
    (setq tape (il-run-kit-tape (il-style-by-id (il-get "style" x))))
    (setq style (il-extr-style template choices tape built))
    (if (null (member style built)) (setq built (append built (list style))))
    (if (= (il-get "style" x) (il-j style "id"))
      (setq same (1+ same))
      (progn
        (il-save-style style)
        (setq hint (il-restyle-run ename style) changed (1+ changed))
        (princ (strcat "\n" (il-str id) ": " (il-hint-text hint)))
      )
    )
  )
  (foreach style built
    (setq listed (il-kit-tape-status template (il-j style "tape")))
    (if (= listed "not_listed")
      (princ (strcat "\n" (il-style-label style) ": " (il-str (il-j (il-j style "tape") "template"))
                     " is not one of the tapes " (il-str (il-j template "code")) " lists."))
    )
  )
  (if (> changed 0) (il-update-all nil))
  (princ (strcat "\n" (itoa changed) " run" (if (= changed 1) "" "s") " now in " (il-str (il-j template "code"))
                 (if (> same 0) (strcat "; " (itoa same) " already had it") "") "."))
  (if (> changed 0) (princ "\nRun ILCHECK for bends, tape fit and watts, then ILQUOTE: the next import updates their schedule lines."))
  (il-end)
)

;; --- Runs: ILTAPE, ILCONVERT, ILJUMPER -------------------------------------------------------------

(defun il-run-layer (style)
  (if (member (il-style-family style) '("Linear Fixture" "Extrusion Kit")) "E-LITE-EXTR" "E-LITE-TAPE")
)

;; The run as the model sees it, from its polyline and XData.
(defun il-run-from-entity (ename / x)
  (setq x (il-xget ename))
  (list
    (cons "ename" ename)
    (cons "id" (il-get "id" x))
    (cons "handle" (il-handle ename))
    (cons "fixture_type" (il-get "type" x))
    (cons "room" (il-get "room" x))
    (cons "location" (il-get "location" x))
    (cons "style" (il-get "style" x))
    (cons "vertices" (il-lw-vertices ename))
    (cons "closed" (il-lw-closed ename))
    (cons "breaks" (il-run-breaks x))
    (cons "spans" (il-run-spans x))
    (cons "start_feed" (il-get "start_feed" x))
    (cons "lead_in" (il-number (il-get "lead_in" x)))
    (cons "jumper_in" (il-number (il-get "jumper_in" x)))
    (cons "feed_method" (if (il-get "feed" x) (il-get "feed" x) "end"))
    (cons "feed_handles" (if (il-get "feed_handles" x) (il-split (il-get "feed_handles" x) ",")))
    (cons "cabinet" (il-get "cabinet" x))
    (cons "psu_hint" (il-get "psu_hint" x))
    (cons "notes" (il-get "notes" x))
    (cons "line_key" (il-get "line_key" x))
    (cons "configured_name" (il-get "configured_name" x))
    (cons "config_hash" (il-get "config_hash" x))
    (cons "part_number" (il-get "part_number" x))
    (cons "server_in" (il-number (il-get "server_in" x)))
    (cons "copies" (il-number (il-get "copies" x)))
    (cons "label" (il-get "label" x))
    (cons "layout" (cdr (assoc 410 (entget ename))))
  )
)

;; Colour by state: green ok, yellow a hint to look at, red an error (ByLayer once imported); a custom
;; style's run shows the style's colour when ok or imported (il-run-color).
(defun il-color-run (ename severity / data color)
  (setq color (il-run-color severity (il-style-by-id (il-get "style" (il-xget ename)))))
  (setq data (entget ename))
  (entmod (if (assoc 62 data) (subst (cons 62 color) (assoc 62 data) data) (append data (list (cons 62 color)))))
)

;; Ask what to do when the run is over the max run (a proposal; the configurator builds it).
(defun il-over-max (ename hint / answer)
  (princ (strcat "\nOver the " (il-num->str (il-get "max_run_ft" hint) 1) " ft max run ("
                 (il-num->str (il-get "pct_of_max" hint) 0) "%). The build splits into "
                 (itoa (il-get "runs_count" hint)) " runs: " (il-join (mapcar '(lambda (x) (il-num->str x 2)) (il-get "runs_in" hint)) " + ") " in."))
  (initget "Split Double Center")
  (setq answer (getkword "\nFeed [Split into runs/Double-end/Center] <Split>: "))
  (cond
    ((= answer "Double") (il-xupdate ename '(("feed" . "double-end"))))
    ((= answer "Center") (il-xupdate ename '(("feed" . "center"))))
    (T (il-xupdate ename '(("feed" . "end")))
       (il-add-override "TAPE_RUN_TOO_LONG" (il-get "id" (il-xget ename)) "Split into runs at the configurator's max run"))
  )
)

;; Turn ENAME (an LWPOLYLINE) into a run of the current style; returns the run id.
(defun il-make-run (ename fixture-type / style id layer data hint)
  (setq style (il-style-by-id *il-style*) id (il-next-id "RUN" (strcat fixture-type "-")))
  (setq layer (il-run-layer style) data (entget ename))
  (entmod (subst (cons 8 layer) (assoc 8 data) data))
  (il-xset ename (list (cons "kind" "RUN") (cons "id" id) (cons "type" fixture-type) (cons "style" *il-style*)
                       (cons "start_feed" "End") (cons "lead_in" "0") (cons "feed" "end")))
  (setq hint (il-run-hint (il-run-from-entity ename) style (il-catalog)))
  (princ (strcat "\n" id ": " (il-hint-text hint)))
  (if (> (il-get "runs_count" hint) 1) (il-over-max ename hint))
  (il-color-run ename (if (> (il-get "runs_count" hint) 1) "warning" "ok"))
  (il-tag-run ename)
  id
)

(defun il-require-style ()
  (if (null *il-style*) (setq *il-style* (il-setting "current_style")))
  (if (not (il-style-by-id *il-style*))
    (progn (princ "\nChoose a run style first: ILSTYLE.") (exit))
  )
)

(defun il-ask-type ()
  (if (and (= *il-fixture-type* "L1") (il-setting "fixture_type")) (setq *il-fixture-type* (il-setting "fixture_type")))
  (setq *il-fixture-type* (il-trim (il-ask "Schedule Type for these runs (for example L1)" *il-fixture-type*)))
  (if (= *il-fixture-type* "") (setq *il-fixture-type* "L1"))
  (il-set-setting "fixture_type" *il-fixture-type*)
)

(defun c:ILTAPE (/ before ename more count)
  (il-begin)
  (il-require-catalog)
  (il-require-style)
  (il-ask-type)
  (setvar "CLAYER" (progn (il-assets-ensure) (il-run-layer (il-style-by-id *il-style*))))
  (setq more T count 0)
  (while more
    (princ (if (= count 0)
             "\nDraw the run from its feed end (lines and arcs). Enter finishes the run."
             "\nDraw the next run of this style, or press Enter to stop."))
    (setq before (entlast))
    (command "_.PLINE")
    (while (> (getvar "CMDACTIVE") 0) (command pause))
    (setq ename (entlast))
    (cond
      ((or (null ename) (equal before ename) (/= (cdr (assoc 0 (entget ename))) "LWPOLYLINE")) (setq more nil))
      ((< (il-get "length_in" (il-path-length (il-lw-vertices ename) (il-lw-closed ename))) 0.01)
        (entdel ename)
        (princ "\nThat run has no length and was not kept."))
      (T (il-make-run ename *il-fixture-type*) (setq count (1+ count)))
    )
  )
  (if (> count 1) (princ (strcat "\n" (itoa count) " runs drawn.")))
  (il-end)
)

(defun c:ILCONVERT (/ ss index ename pieces closed join chains made count skipped tolerance vertices closed-p)
  (il-begin)
  (il-require-catalog)
  (il-require-style)
  (princ "\nSelect lines, arcs and polylines to make into runs of the current style.")
  (if (setq ss (ssget '((0 . "LWPOLYLINE,LINE,ARC"))))
    (progn
      (setq index 0 count 0 skipped 0)
      (repeat (sslength ss)
        (setq ename (ssname ss index) index (1+ index))
        (cond
          ((il-kind ename) (setq skipped (1+ skipped)))
          ((and (= (cdr (assoc 0 (entget ename))) "LWPOLYLINE") (il-lw-closed ename)) (setq closed (cons ename closed)))
          (T (setq pieces (cons ename pieces)))
        )
      )
      (setq pieces (reverse pieces) closed (reverse closed))
      (if (> (length pieces) 1)
        (progn
          (initget "Yes No")
          (setq join (/= (getkword "\nJoin pieces that meet end to end into one run? [Yes/No] <Yes>: ") "No"))
        )
      )
      (if (or pieces closed) (il-ask-type))
      (setq tolerance (max 0.01 (* 0.005 (il-symbol-scale))))
      (setq index 0)
      (setq chains (if join
                     (il-chain-pieces (mapcar 'il-piece-of pieces) tolerance)
                     (mapcar '(lambda (e) (setq index (1+ index)) (cons (il-piece-of e) (list (1- index)))) pieces)))
      (setvar "CLAYER" (progn (il-assets-ensure) (il-run-layer (il-style-by-id *il-style*))))
      (foreach chain chains
        (setq vertices (car chain))
        (if (and (null (cddr chain)) (= (cdr (assoc 0 (entget (nth (cadr chain) pieces)))) "LWPOLYLINE"))
          (setq made (nth (cadr chain) pieces))
          (progn
            (setq closed-p (and (> (length vertices) 2) (il-same-point (car vertices) (last vertices) tolerance)))
            (if closed-p (setq vertices (il-butlast vertices)))
            (setq made (il-make-lwpolyline vertices closed-p (nth (cadr chain) pieces)))
            (foreach i (cdr chain) (entdel (nth i pieces)))
          )
        )
        (il-make-run made *il-fixture-type*)
        (setq count (1+ count))
      )
      (foreach ename closed (il-make-run ename *il-fixture-type*) (setq count (1+ count)))
      (princ (strcat "\n" (itoa count) " runs made"
                     (if (> skipped 0) (strcat "; " (itoa skipped) " were already ilLumenate objects and were left as they are") "")
                     "."))
    )
  )
  (il-end)
)

;; The index of the vertex of ENAME nearest POINT.
(defun il-nearest-vertex (ename point / best best-distance index d)
  (setq index 0)
  (foreach vertex (il-lw-vertices ename)
    (setq d (distance (list (car vertex) (cadr vertex)) (list (car point) (cadr point))))
    (if (or (null best-distance) (< d best-distance)) (setq best index best-distance d))
    (setq index (1+ index))
  )
  best
)

(defun il-run-breaks (x) (if (il-get "breaks" x) (mapcar 'atoi (il-split (il-get "breaks" x) ","))))

;; ILJUMPER: pick the run where a jumper joins two segments. At a vertex the jumper goes there (pick it
;; again to take it off); elsewhere on a line or arc a vertex is added at that point.
(defun c:ILJUMPER (/ point ename vertices target index x breaks spans cable removed span)
  (il-begin)
  (initget "Span")
  (setq point (getpoint "\nPoint on the run where the jumper goes (object snaps work), or [Span] to mark a gap: "))
  (if (= point "Span")
    (setq point (getpoint "\nWhere the tape stops at the gap, or a point inside a span to remove it (object snaps work): ") span T)
  )
  (cond
    ((null point))
    ((null (setq ename (il-run-at point)))
      (princ "\nNo ilLumenate run at that point. Snap to the run (Nearest, Endpoint, Midpoint...)."))
    (span (il-jumper-span ename point))
    (T
      (il-snap-note ename point)
      (setq vertices (il-lw-vertices ename) x (il-xget ename) breaks (il-run-breaks x) spans (il-run-spans x))
      (setq target (il-jumper-target vertices point *il-snap-tolerance*))
      (cond
        ((and (= (car target) "split") (member (cadr target) spans))
          (il-jumper-span ename point) (setq index 'done))
        ((= (car target) "split")
          (setq index (il-run-vertex-at ename point) x (il-xget ename) breaks (vl-sort (cons index (il-run-breaks x)) '<)))
        ((or (= (cadr target) 0) (= (cadr target) (1- (length vertices))))
          (setq index nil))
        ((member (cadr target) breaks)
          (setq breaks (vl-remove (cadr target) breaks) index (cadr target) removed T))
        (T (setq index (cadr target) breaks (vl-sort (cons index breaks) '<)))
      )
      (cond
        ((eq index 'done))
        ((null index) (princ "\nThat is the end of the run. A jumper joins two segments: pick a point along the run."))
        (T
          (if (not removed)
            (progn
              (initget 4)
              (setq cable (getreal (strcat "\nJumper cable length in inches <" (if (il-get "jumper_in" x) (il-get "jumper_in" x) "12") ">: ")))
            )
          )
          (il-xupdate ename (list (cons "breaks" (il-join breaks ","))
                                  (cons "jumper_in" (if cable (il-num->str cable 2) (if (il-get "jumper_in" x) (il-get "jumper_in" x) "12")))))
          (princ (strcat "\n" (il-get "id" x) ": " (if removed "jumper removed; " "")
                         (if breaks (strcat (itoa (1+ (length breaks))) " segments joined by " (itoa (length breaks))
                                            " jumper" (if (= (length breaks) 1) "" "s") " of " (il-str (il-get "jumper_in" (il-xget ename))) " in.")
                                    "no jumpers at points.")))
          (il-tag-run ename)
        )
      )
    )
  )
  (il-end)
)

;; Snapped points are exact: a pick within this many inches of a vertex is that vertex, else a vertex is
;; added exactly where it was picked.
(setq *il-snap-tolerance* 0.01)

(setq *il-feed-directions* '("End" "Back" "Left" "Right" "Side" "Endcap"))

;; ILFEED: pick the run near the end where power comes in. The run is turned round if it was drawn
;; from the other end (the feed is always its first vertex), then the feed details are asked.
(defun c:ILFEED (/ point ename x vertices lead feed method leads names choice)
  (il-begin)
  (setq point (getpoint "\nPoint at the run's feed end (snap to its Endpoint): "))
  (cond
    ((null point))
    ((null (setq ename (il-run-at point)))
      (princ "\nNo ilLumenate run at that point. Snap to the end of the run."))
    (T
      (setq vertices (il-lw-vertices ename) x (il-xget ename))
      (if (and (not (il-lw-closed ename))
               (< (distance (il-xy (last vertices)) (il-xy point)) (distance (il-xy (car vertices)) (il-xy point))))
        (progn
          (il-lw-set-vertices ename (il-reverse-vertices vertices))
          (il-save-run-links ename (il-reverse-breaks (il-run-breaks x) (length vertices)) (il-reverse-spans (il-run-spans x) (length vertices)))
          (princ "\nRun turned round: it now starts at this end.")
        )
      )
      (setq x (il-xget ename))
      (setq feed (il-choose "Start feed direction (where the lead leaves the tape)" *il-feed-directions*
                            (1+ (if (vl-position (il-get "start_feed" x) *il-feed-directions*) (vl-position (il-get "start_feed" x) *il-feed-directions*) 0))))
      ;; The template's standard leads first, when it has them; else (or "Type a length") inches as before.
      (setq leads (if *il-catalog* (il-style-feed-lengths *il-catalog* (il-style-by-id (il-get "style" x)))))
      (if leads
        (progn
          (setq names (cons "Type a length" (mapcar '(lambda (entry) (strcat (il-str (il-j entry "label")) " ("
                                                                             (il-num->str (* 12 (il-j entry "ft")) 0) " in)"))
                                                    leads)))
          (setq choice (il-choose "Lead cable from the run to its power supply" names 1))
          (if (and choice (/= choice "Type a length"))
            (setq lead (* 12.0 (il-j (nth (1- (vl-position choice names)) leads) "ft")))
          )
        )
      )
      (if (null lead)
        (progn
          (initget 4)
          (setq lead (getreal (strcat "\nLead cable from the run to its power supply, inches <" (il-str (il-get "lead_in" x)) ">: ")))
        )
      )
      (initget "End Double Center Multi")
      (setq method (getkword (strcat "\nFeed method [End/Double-end/Center/Multi-feed] <" (il-str (il-get "feed" x)) ">: ")))
      (il-xupdate ename (list (cons "start_feed" (if feed feed (il-get "start_feed" x)))
                              (cons "lead_in" (if lead (il-num->str lead 2) (il-get "lead_in" x)))
                              (cons "feed" (cond ((= method "Double") "double-end") ((= method "Center") "center") ((= method "Multi") "multi-feed") ((= method "End") "end") (T (il-get "feed" x))))))
      (il-tag-run ename)
    )
  )
  (il-end)
)

(defun il-scale-text (factor / inches)
  (setq inches (/ 12.0 factor))
  (cond
    ((equal inches 1.0 1e-6) "1\" = 1'-0\"")
    ((equal inches 0.75 1e-6) "3/4\" = 1'-0\"")
    ((equal inches 0.5 1e-6) "1/2\" = 1'-0\"")
    ((equal inches 0.375 1e-6) "3/8\" = 1'-0\"")
    ((equal inches 0.25 1e-6) "1/4\" = 1'-0\"")
    ((equal inches 0.1875 1e-6) "3/16\" = 1'-0\"")
    ((equal inches 0.125 1e-6) "1/8\" = 1'-0\"")
    ((equal inches 0.0625 1e-6) "1/16\" = 1'-0\"")
    (T (strcat "1:" (il-num->str factor 2)))
  )
)

(defun il-piece-of (ename / data center vertices)
  (setq data (entget ename))
  (setq vertices
    (cond
      ((= (cdr (assoc 0 data)) "LINE")
        (list (append (il-xy (cdr (assoc 10 data))) '(0.0)) (append (il-xy (cdr (assoc 11 data))) '(0.0))))
      ((= (cdr (assoc 0 data)) "ARC")
        (il-arc-piece (cdr (assoc 10 data)) (cdr (assoc 40 data)) (cdr (assoc 50 data)) (cdr (assoc 51 data))))
      (T (il-lw-vertices ename))
    )
  )
  (if (and (assoc 210 data) (< (cadddr (assoc 210 data)) 0) (/= (cdr (assoc 0 data)) "LINE"))
    (setq vertices (mapcar '(lambda (v) (list (- (car v)) (cadr v) (- (il-bulge v)))) vertices))
  )
  vertices
)

(defun il-make-lwpolyline (vertices closed like / data)
  (setq data (entget like))
  (entmake (append (list '(0 . "LWPOLYLINE") '(100 . "AcDbEntity") (assoc 8 data))
                   (if (assoc 410 data) (list (assoc 410 data)))
                   (list '(100 . "AcDbPolyline") (cons 90 (length vertices)) (cons 70 (if closed 1 0)))
                   (apply 'append (mapcar '(lambda (v) (list (list 10 (car v) (cadr v)) (cons 42 (il-bulge v)))) vertices))))
  (entlast)
)

(defun il-run-spans (x) (if (il-get "spans" x) (mapcar 'atoi (il-split (il-get "spans" x) ","))))

(defun il-save-run-links (ename breaks spans)
  (il-xupdate ename (list (cons "breaks" (il-join breaks ",")) (cons "spans" (il-join spans ","))))
)

(defun il-run-vertex-at (ename point / vertices target x)
  (setq vertices (il-lw-vertices ename) target (il-jumper-target vertices point *il-snap-tolerance*))
  (if (= (car target) "split")
    (progn
      (setq x (il-xget ename))
      (il-lw-set-vertices ename (il-insert-vertex vertices (cadr target) (caddr target)))
      (il-save-run-links ename (il-shift-breaks (il-run-breaks x) (cadr target)) (il-split-spans (il-run-spans x) (cadr target)))
      (1+ (cadr target))
    )
    (cadr target)
  )
)

(defun il-span-length (vertices spans / total)
  (setq total 0.0)
  (foreach s spans (setq total (+ total (il-segment-length (nth s vertices) (nth (1+ s) vertices) (il-bulge (nth s vertices))))))
  total
)

(defun il-jumper-span (ename first / second a b x spans breaks vertices group low target)
  (setq vertices (il-lw-vertices ename) x (il-xget ename) spans (il-run-spans x))
  (setq target (il-jumper-target vertices first *il-snap-tolerance*))
  (setq group (if (= (car target) "split") (il-span-group spans (cadr target))))
  (if group
    (progn
      (il-save-run-links ename (il-run-breaks x) (vl-remove-if '(lambda (s) (member s group)) spans))
      (princ (strcat "\n" (il-get "id" x) ": jumper span removed; that stretch counts as tape again."))
    )
    (if (setq second (getpoint first "\nWhere the tape starts again after the gap (object snaps work): "))
      (progn
        (il-snap-note ename first)
        (il-snap-note ename second)
        (setq first (il-segment-point-on ename first) second (il-segment-point-on ename second))
        (il-run-vertex-at ename first)
        (il-run-vertex-at ename second)
        (setq a (il-vertex-index-at ename first) b (il-vertex-index-at ename second))
        (if (> a b) (setq low b b a a low))
        (if (= a b)
          (princ "\nPick two different points along the run.")
          (progn
            (setq x (il-xget ename) vertices (il-lw-vertices ename) spans (il-run-spans x) breaks (il-run-breaks x) low a)
            (while (< low b) (if (not (member low spans)) (setq spans (cons low spans))) (setq low (1+ low)))
            (setq spans (vl-sort spans '<) breaks (vl-remove-if '(lambda (i) (and (>= i a) (<= i b))) breaks))
            (il-save-run-links ename breaks spans)
            (princ (strcat "\n" (il-get "id" x) ": jumper span of "
                           (il-num->str (il-span-length vertices (il-span-group spans a)) 2)
                           " in. It is jumper cable, not tape, and its drawn length is the jumper's length."))
          )
        )
      )
    )
  )
  (il-tag-run ename)
)

(defun il-tag-index (/ ss index ename owner result pair)
  (if (setq ss (ssget "_X" (list '(0 . "INSERT") (list -3 (list *il-app*)))))
    (progn
      (setq index 0)
      (repeat (sslength ss)
        (setq ename (ssname ss index) index (1+ index) owner (il-get "owner" (il-xget ename)))
        (if owner
          (setq result (if (setq pair (assoc owner result))
                         (subst (cons owner (cons ename (cdr pair))) pair result)
                         (cons (list owner ename) result)))
        )
      )
    )
  )
  result
)

(defun il-run-anchor (run)
  (if (il-get "closed" run) (il-centroid (il-get "vertices" run)) (il-path-point (il-get "vertices" run) 0.5))
)

(defun il-pick-tolerance (/ box size screen)
  (setq box (getvar "PICKBOX") size (getvar "VIEWSIZE") screen (getvar "SCREENSIZE"))
  (if (and (numberp box) (numberp size) (listp screen) (numberp (cadr screen)) (> (cadr screen) 0))
    (max 1e-6 (* 1.5 box (/ size (cadr screen))))
    0.5
  )
)

(defun il-run-at (point / tolerance best best-d d near picked)
  (setq tolerance (il-pick-tolerance))
  (foreach ename (il-entities "RUN")
    (setq d (il-distance-to-path (il-lw-vertices ename) (il-lw-closed ename) point))
    (if (and d (<= d tolerance))
      (progn
        (if (and best-d (< (abs (- d best-d)) *il-snap-tolerance*)) (setq near T))
        (if (or (null best-d) (< d (- best-d *il-snap-tolerance*))) (setq best ename best-d d near nil))
      )
    )
  )
  (if near
    (progn
      (setq picked (entsel "\nMore than one run meets at that point. Select the one you mean: "))
      (if (and picked (= (il-kind (car picked)) "RUN")) (car picked))
    )
    best
  )
)

(defun il-snap-note (ename point / d)
  (setq d (il-distance-to-path (il-lw-vertices ename) (il-lw-closed ename) point))
  (if (and d (> d *il-snap-tolerance*))
    (princ (strcat "\nThat point is " (il-num->str d 2) " in off the run; using the nearest point on it. Snap to the run to be exact."))
  )
)

(defun il-vertex-index-at (ename point / found index)
  (setq index 0)
  (foreach vertex (il-lw-vertices ename)
    (if (and (null found) (<= (distance (il-xy vertex) (il-xy point)) *il-snap-tolerance*)) (setq found index))
    (setq index (1+ index))
  )
  (if found found (il-nearest-vertex ename point))
)

(defun il-segment-point-on (ename point / target vertices)
  (setq vertices (il-lw-vertices ename) target (il-jumper-target vertices point *il-snap-tolerance*))
  (if (= (car target) "split") (append (il-xy (cadddr target)) '(0.0)) (append (il-xy (nth (cadr target) vertices)) '(0.0)))
)

;; --- Tags ---------------------------------------------------------------------------------------

(defun il-delete-tags (owner-handle)
  (foreach ename (il-owned-tags owner-handle) (entdel ename))
  (if *il-tag-index* (setq *il-tag-index* (vl-remove-if '(lambda (pair) (= (car pair) owner-handle)) *il-tag-index*)))
)

;; Where RUN is fed, as drawn: its first vertex, both ends for double-end feeding, halfway for a centre feed.
(defun il-feed-points (run / vertices)
  (setq vertices (il-get "vertices" run))
  (cond ((= (il-get "feed_method" run) "double-end") (list (il-xy (car vertices)) (il-xy (last vertices))))
        ((= (il-get "feed_method" run) "center") (list (il-path-point vertices 0.5)))
        (T (list (il-xy (car vertices)))))
)

;; (Re)place the run's tag halfway along it with id, style, lengths and part number, and its markers.
;; Feed and jumper markers of RUN, owned by it so ILUPDATE redraws them: the feed at the first vertex
;; (both ends for double-end feeding, halfway along for a centre feed), a jumper at every break.
(defun il-run-markers (run owner / vertices count points)
  (setq vertices (il-get "vertices" run) count (length vertices))
  (setq points (il-feed-points run))
  (foreach point points
    (il-xset (il-insert "IL-FEED" (list (car point) (cadr point) 0.0) (il-symbol-scale) "E-LITE-FEED" nil)
             (list (cons "kind" "TAG") (cons "owner" owner)))
  )
  (foreach index (il-get "breaks" run)
    (if (and (> index 0) (< index (1- count)))
      (il-xset (il-insert "IL-JUMPER" (append (il-xy (nth index vertices)) '(0.0)) (il-symbol-scale) "E-LITE-FEED" nil)
               (list (cons "kind" "TAG") (cons "owner" owner)))
    )
  )
  (foreach index (il-get "spans" run)
    (if (< index (1- count))
      (il-xset (il-insert "IL-JUMPER" (append (il-segment-point (nth index vertices) (nth (1+ index) vertices) (il-bulge (nth index vertices)) 0.5) '(0.0))
                          (il-symbol-scale) "E-LITE-FEED" nil)
               (list (cons "kind" "TAG") (cons "owner" owner)))
    )
  )
)

;; Feed and jumper markers placed by toolkit 0.4.2 and earlier had no owner: ILUPDATE redraws them.
(defun il-clear-loose-markers (/ ss index ename)
  (if (setq ss (ssget "_X" '((0 . "INSERT") (2 . "IL-FEED,IL-JUMPER"))))
    (progn
      (setq index 0)
      (repeat (sslength ss)
        (setq ename (ssname ss index) index (1+ index))
        (if (null (il-get "owner" (il-xget ename))) (entdel ename))
      )
    )
  )
)

(defun il-tag-run (ename / run style hint tag legacy view)
  (setq run (il-run-from-entity ename) style (il-style-by-id (il-get "style" run)))
  (setq hint (il-run-hint run style (il-catalog)))
  (setq *il-layout* (cdr (assoc 410 (entget ename))))
  (il-delete-tags (il-handle ename))
  (il-run-markers run (il-handle ename))
  (setq legacy (list (cons "TAG" (strcat (il-get "id" run) (if (> (il-run-copies run) 1) (strcat " x" (itoa (il-run-copies run))) "")))
                     (cons "STYLE" (if style (il-style-label style) "no style"))
                     (cons "LENGTH" (strcat (if (il-get "server_in" run)
                                              (strcat (il-num->str (il-get "server_in" run) 2) " in built")
                                              (il-hint-text hint))
                                            (il-kits-text (il-style-kits (il-catalog) style (il-get "length_in" hint)))))
                     (cons "PART" (il-get "part_number" run))))
  ;; ILTAGS: the run's view (its own, its Type's, the drawing's); "none" leaves the tag out.
  (setq view (il-tag-resolve "RUN" (il-get "tags" (il-xget ename)) (il-get "fixture_type" run) (il-settings)))
  (if (/= view "none")
    (progn
      (setq tag (il-insert "IL-RUNTAG" (il-run-anchor run) (il-symbol-scale) "E-ANNO-TAGS" legacy))
      (il-xset tag (list (cons "kind" "TAG") (cons "owner" (il-handle ename))))
      (il-show-tag tag "RUN" view
                   (list (cons "id" (il-get "TAG" legacy)) (cons "type" (il-get "fixture_type" run))
                         (cons "style" (il-get "STYLE" legacy)) (cons "length" (il-get "LENGTH" legacy))
                         (cons "part" (il-get "part_number" run)))
                   nil)
    )
  )
  (setq *il-layout* nil)
  tag
)

;; Show tag ENAME (an insert of KIND, "RUN" "GROUP" "CABINET" "WIRE" "PSU") in VIEW: Standard ("")
;; writes LEGACY ((attribute . text) ...) with the block's own visibility (nil LEGACY: the tag was just
;; inserted that way); any other view writes its lines (il-tag-lines of VALUES), hiding the blank ones.
(defun il-show-tag (ename kind view values legacy / block item)
  (if (= view "")
    (if legacy
      (progn
        (setq block (il-block-data (cdr (assoc 2 (entget ename)))))
        (foreach pair legacy
          (setq item (if block (il-attdef-item block (car pair))))
          (il-set-attribute-shown ename (car pair) (cdr pair) (if item (nth 6 item) T))
        )
      )
    )
    (foreach pair (il-tag-lines kind view values)
      (il-set-attribute-shown ename (car pair) (cdr pair) (/= (cdr pair) ""))
    )
  )
  ename
)

;; --- Copies and symbol scale ------------------------------------------------------------------

;; Kinds that carry an id, and the attribute that shows it (on the entity when it is a block, else
;; on the tag it owns). Run tags are redrawn by il-tag-run, so runs need none.
(setq *il-copy-kinds* '(("RUN" nil) ("GROUP" "TAG") ("ROOM" "ID") ("WIRE" "TAG") ("CABINET" "TAG") ("PSU" "TAG") ("CONTROL" "TAG")
                        ("FIXTURE" nil)))

;; What a copy must not inherit: the portal line its original was imported as, the runs a PSU
;; feeds, a fixed DMX address. A copied group keeps its run list until il-relink-group-copies swaps
;; it for the copies of those runs.
(setq *il-copy-resets*
  '(("RUN" ("line_key") ("configured_name") ("config_hash") ("part_number") ("server_in") ("feed_handles"))
    ("GROUP" ("line_key") ("configured_name") ("config_hash") ("part_number"))
    ("PSU" ("runs"))
    ("CONTROL" ("start" . "auto"))))

;; Where an entity sits: a block's insertion point, a cabinet outline's centre (the middle of its
;; bounding box, so a stretched outline still has one), another polyline's centroid.
(defun il-ref-point (ename / data)
  (setq data (entget ename))
  (cond
    ((= (cdr (assoc 0 data)) "INSERT") (cdr (assoc 10 data)))
    ((= (il-kind ename) "CABINET") (il-bbox-center (il-lw-vertices ename)))
    (T (il-centroid (il-lw-vertices ename)))
  )
)

(defun il-owned-tags (owner-handle / ss index ename result)
  (if *il-tag-index*
    (vl-remove-if-not '(lambda (e) (entget e)) (cdr (assoc owner-handle *il-tag-index*)))
    (progn
      (if (setq ss (ssget "_X" (list '(0 . "INSERT") (list -3 (list *il-app*)))))
        (progn
          (setq index 0)
          (repeat (sslength ss)
            (setq ename (ssname ss index) index (1+ index))
            (if (= (il-get "owner" (il-xget ename)) owner-handle) (setq result (cons ename result)))
          )
        )
      )
      result
    )
  )
)

;; Tags copied with an entity still name the original as owner: give the copy the ones nearer to it.
(defun il-adopt-tags (original copy attribute id / here there point)
  (setq here (il-ref-point copy) there (il-ref-point original))
  (foreach tag (il-owned-tags (il-handle original))
    (setq point (cdr (assoc 10 (entget tag))))
    (if (< (distance point here) (distance point there))
      (progn
        (il-xupdate tag (list (cons "owner" (il-handle copy))))
        (if attribute (il-set-attribute tag attribute id))
      )
    )
  )
)

;; COPY, ARRAY and paste duplicate XData, id included. Give every copy its own id, drop what it must
;; not inherit, and record each entity's own handle ("self") so later copies are told apart. A copied
;; fixture takes the next free FX- number.
(defun il-fix-copies (verbose / kind attribute enames x records copy original old id block-p copied)
  (setq *il-fixture-ids* nil)
  (foreach row *il-copy-kinds*
    (setq kind (car row) attribute (cadr row) enames (il-entities kind) records nil)
    (foreach ename enames
      (setq x (il-xget ename))
      (setq records (cons (list ename (il-get "id" x) (il-get "self" x) (il-handle ename)) records))
    )
    (foreach pair (il-copies (reverse records))
      (setq copy (car pair) original (handent (cdr pair)) old (il-get "id" (il-xget copy)))
      (setq id (if (= kind "FIXTURE") (il-take-fixture-id) (il-next-id kind (il-id-prefix old)))
            block-p (= (cdr (assoc 0 (entget copy))) "INSERT"))
      (il-xupdate copy (cons (cons "id" id) (cdr (assoc kind *il-copy-resets*))))
      (if (and attribute block-p) (il-set-attribute copy attribute id))
      (if original (il-adopt-tags original copy (if block-p nil attribute) id))
      (if verbose (princ (strcat "\nCopy of " old " is now " id ".")))
      (setq copied (cons (list kind old id copy) copied))
    )
    (foreach ename enames
      (if (/= (il-get "self" (il-xget ename)) (il-handle ename))
        (il-xupdate ename (list (cons "self" (il-handle ename))))
      )
    )
  )
  (il-relink-group-copies copied)
)

;; A group tag copied with its runs (COPY or ARRAY of a whole shelving bay) lists those runs' copies:
;; for each run of the original, its copy nearest the new tag. Runs not copied with it are left out.
(defun il-relink-group-copies (copied / runs x point kept best best-d d)
  (setq runs (vl-remove-if-not '(lambda (row) (= (car row) "RUN")) copied))
  (foreach row copied
    (if (= (car row) "GROUP")
      (progn
        (setq x (il-xget (cadddr row)) point (il-xy (il-ref-point (cadddr row))) kept nil)
        (foreach old (il-id-list (il-get "runs" x))
          (setq best nil best-d nil)
          (foreach candidate runs
            (if (= (cadr candidate) old)
              (progn
                (setq d (distance point (il-xy (il-ref-point (cadddr candidate)))))
                (if (or (null best-d) (< d best-d)) (setq best candidate best-d d))
              )
            )
          )
          (if best (setq kept (append kept (list (caddr best))) runs (vl-remove best runs)))
        )
        (il-xupdate (cadddr row) (list (cons "runs" (if kept (il-join kept ",")))))
      )
    )
  )
)

;; Resize every placed toolkit symbol by FACTOR about its insertion point; title blocks stay 1:1, and
;; fixtures of a symbol-size type resize too (il-rescale-fixtures; real-size ones never do).
(defun il-rescale-symbols (factor / ss index ename data base next count)
  (setq count 0)
  (if (setq ss (ssget "_X" '((0 . "INSERT") (2 . "IL-*"))))
    (progn
      (setq index 0)
      (repeat (sslength ss)
        (setq ename (ssname ss index) index (1+ index) data (entget ename))
        (if (not (il-starts-with (cdr (assoc 2 data)) "IL-TB-"))
          (progn
            (setq base (cdr (assoc 10 data)))
            (foreach code '(41 42 43)
              (if (assoc code data) (setq data (subst (cons code (* factor (cdr (assoc code data)))) (assoc code data) data)))
            )
            (entmod data)
            (setq next (entnext ename))
            (while (and next (= (cdr (assoc 0 (setq data (entget next)))) "ATTRIB"))
              (setq data (subst (cons 10 (il-scale-about base (cdr (assoc 10 data)) factor)) (assoc 10 data) data))
              (if (and (assoc 11 data) (or (/= 0 (il-num-or-0 (cdr (assoc 72 data)))) (/= 0 (il-num-or-0 (cdr (assoc 74 data))))))
                (setq data (subst (cons 11 (il-scale-about base (cdr (assoc 11 data)) factor)) (assoc 11 data) data))
              )
              (setq data (subst (cons 40 (* factor (cdr (assoc 40 data)))) (assoc 40 data) data))
              (entmod data)
              (setq next (entnext next))
            )
            (entupd ename)
            (setq count (1+ count))
          )
        )
      )
    )
  )
  (+ count (il-rescale-fixtures factor))
)

(defun il-num-or-0 (value) (if (numberp value) value 0))

;; --- Site: ILSCALE, ILROOM, ILCAB, ILPSU, ILCONNECT, ILWIRE, ILROUTE -----------------------------

(defun c:ILSCALE (/ ss first second measured actual factor)
  (il-begin)
  (princ "\nSelect the underlay to calibrate (PDF underlay, image or xref).")
  (if (and (setq ss (ssget))
           (setq first (getpoint "\nFirst point of a known dimension: "))
           (setq second (getpoint first "\nSecond point: ")))
    (progn
      (setq measured (distance first second))
      (if (< measured 1e-6)
        (princ "\nThose are the same point. Pick both ends of a dimension you know.")
        (progn
          (initget 6)
          (setq actual (getdist "\nTrue length of that dimension (inches, or feet with ', for example 12'6\"): "))
          (if actual
            (progn
              (setq factor (/ actual measured))
              (command "_.SCALE" ss "" "_non" first factor)
              (il-set-setting "scale_verified" 'IL-TRUE)
              (princ (strcat "\nScaled by " (il-num->str factor 6) ". Scale verified."))
            )
          )
        )
      )
    )
  )
  (il-end)
)

;; TEXT as a CAD id (the ilq/2 CadId: 1 to 40 letters, digits, ".", "_" or "-", starting with a letter or
;; digit). Apostrophes and quotes are dropped and any other character becomes "-", so a name that was
;; already valid keeps its id: "117 MEN'S RESTROOM" -> "117-MENS-RESTROOM".
(defun il-id-clean (text / index char code out)
  (setq index 1 out "")
  (while (<= index (strlen text))
    (setq char (substr text index 1) code (ascii char) index (1+ index))
    (cond
      ((or (< 47 code 58) (< 64 code 91) (< 96 code 123) (member char '("." "_" "-"))) (setq out (strcat out char)))
      ((member code '(34 39 96 145 146 147 148 180 8216 8217 8220 8221)))
      (T (setq out (strcat out "-")))
    )
  )
  (while (and (/= out "") (member (substr out 1 1) '("." "_" "-"))) (setq out (substr out 2)))
  (vl-string-right-trim "._-" (substr out 1 40))
)

;; Whether TEXT is a valid CAD id.
(defun il-cad-id-p (text / index code ok)
  (setq ok (and (= (type text) 'STR) (< 0 (strlen text) 41)) index 1)
  (while (and ok (<= index (strlen text)))
    (setq code (ascii (substr text index 1)))
    (setq ok (or (< 47 code 58) (< 64 code 91) (< 96 code 123) (and (> index 1) (member code '(45 46 95))))
          index (1+ index))
  )
  ok
)

(defun il-room-slug (name / id)
  (setq id (il-id-clean (strcat "Z-" (il-trim name))))
  (if (= id "Z") "Z-Room" id)
)

;; Rooms made before 0.10.2 could get an id the package refuses (an apostrophe from the name:
;; "Z-117-MEN'S-RESTROOM"). Give each such room a valid id, cleaned the same way the portal cleans an
;; older package (ilq_schema.repair_room_ids), and update its tag. ILUPDATE then reassigns every run,
;; cabinet, control and fixture in the room. Returns how many rooms changed.
(defun il-repair-room-ids (verbose / rooms used fixed x id new)
  (setq rooms (il-entities "ROOM") fixed 0)
  (setq used (vl-remove nil (mapcar '(lambda (ename) (il-get "id" (il-xget ename))) rooms)))
  (foreach ename rooms
    (setq x (il-xget ename) id (il-get "id" x))
    (if (and id (not (il-cad-id-p id)))
      (progn
        (setq new (il-id-clean id))
        (if (= new "") (setq new "Z-Room"))
        (setq new (il-unique-id new used 40) used (cons new used) fixed (1+ fixed))
        (il-xupdate ename (list (cons "id" new)))
        (foreach tag (il-owned-tags (il-handle ename)) (il-set-attribute tag "ID" new))
        (if verbose (princ (strcat "\nRoom " id " is now " new ".")))
      )
    )
  )
  fixed
)

(defun c:ILROOM (/ picked ename point before name level env id x other)
  (il-begin)
  (il-assets-ensure)
  (initget "Pick")
  (setq picked (entsel "\nSelect the room's closed polyline, or [Pick a point inside]: "))
  (cond
    ((= picked "Pick")
      (if (setq point (getpoint "\nPoint inside the room: "))
        (progn
          (setq before (entlast))
          (command "_.-BOUNDARY" "_Advanced" "_Object" "_Polyline" "" "_non" point "")
          (if (not (equal before (entlast))) (setq ename (entlast)))
        )
      )
    )
    ((and (listp picked) picked (il-kind (car picked)) (/= (il-kind (car picked)) "ROOM"))
      (princ (strcat "\nThat is an ilLumenate " (il-kind (car picked)) ", not a room outline.")))
    ((and (listp picked) picked (= (cdr (assoc 0 (entget (car picked)))) "LWPOLYLINE") (il-lw-closed (car picked)))
      (setq ename (car picked)))
  )
  (if ename
    (progn
      (setq x (il-xget ename))
      (setq name (il-trim (il-ask "Room name" (if (il-get "name" x) (il-get "name" x) "Room"))))
      (if (= name "") (setq name "Room"))
      (setq level (il-ask "Level" (if (il-get "level" x) (il-get "level" x) "L1")))
      (setq env (il-choose "Environment" *il-env-choices*
                           (if (vl-position (il-get "env" x) *il-env-choices*) (1+ (vl-position (il-get "env" x) *il-env-choices*)) 1)))
      (setq id (il-room-slug name))
      (if (and (setq other (il-find-id "ROOM" id)) (not (equal other ename)))
        (progn (setq id (il-next-id "ROOM" (strcat id "-"))) (princ (strcat "\nAnother room is already " (il-room-slug name) "; this one is " id ".")))
      )
      (entmod (subst (cons 8 "E-ANNO-ROOM") (assoc 8 (entget ename)) (entget ename)))
      (il-xset ename (list (cons "kind" "ROOM") (cons "id" id) (cons "name" name) (cons "level" level) (cons "env" env)
                           (cons "self" (il-handle ename))))
      (setq *il-layout* (cdr (assoc 410 (entget ename))))
      (il-delete-tags (il-handle ename))
      (il-xset (il-insert "IL-ROOMTAG" (il-centroid (il-lw-vertices ename)) (il-symbol-scale) "E-ANNO-ROOM"
                 (list (cons "NAME" name) (cons "ID" id) (cons "ENV" env)))
               (list (cons "kind" "TAG") (cons "owner" (il-handle ename))))
      (setq *il-layout* nil)
      (princ (strcat "\nRoom " id " (" env "). Runs and equipment inside it pick it up on ILUPDATE."))
    )
    (if (not (and (listp picked) picked (il-kind (car picked)))) (princ "\nNo closed polyline."))
  )
  (il-end)
)

;; The room containing POINT, as its id.
(defun il-room-at (point / found x)
  (foreach ename (il-entities "ROOM")
    (if (and (null found) (il-point-in-polygon point (il-lw-vertices ename)))
      (setq found (il-get "id" (il-xget ename)))
    )
  )
  found
)

;; --- Cabinets (0.6.2): a real-size outline with a label above its top edge ---
;;
;; A cabinet is a closed LWPOLYLINE on E-POWR-CABN, drawn at true size in drawing inches (not at the
;; symbol scale) so PSUs and controls can be placed inside it. Its label (IL-CABTAG: tag, rating,
;; access note) is owned by the outline and redrawn by ILUPDATE. Everything reads the outline's own
;; geometry, so grips and STRETCH just work. Cabinets placed before 0.6.2 are IL-CABINET blocks; they
;; keep working, and ILCAB Edit turns one into an outline.

;; The last cabinet size drawn, (width depth) in inches; 24 x 18 at first.
(defun il-cabinet-size (/ w d)
  (setq w (il-number (il-setting "cabinet_w_in")) d (il-number (il-setting "cabinet_d_in")))
  (list (if (and w (> w 0)) (float w) 24.0) (if (and d (> d 0)) (float d) 18.0))
)

(defun il-remember-cabinet-size (size)
  (il-set-setting "cabinet_w_in" (car size))
  (il-set-setting "cabinet_d_in" (cadr size))
)

(defun il-size-text (size) (strcat (il-num->str (car size) 2) " x " (il-num->str (cadr size) 2) " in"))

;; True for a cabinet drawn as an outline; one placed before 0.6.2 is an IL-CABINET block.
(defun il-cabinet-outline-p (ename) (= (cdr (assoc 0 (entget ename))) "LWPOLYLINE"))

;; Width and depth of a cabinet: an outline's bounding box, else the last size drawn.
(defun il-cabinet-dims (ename)
  (if (il-cabinet-outline-p ename) (il-bbox-size (il-lw-vertices ename)) (il-cabinet-size))
)

;; Width and depth typed (inches, or feet with ') or measured with two points; Enter keeps SIZE's.
(defun il-ask-cabinet-size (size / w d)
  (initget 6)
  (setq w (getdist (strcat "\nCabinet width, left to right on the plan (inches, or feet with ') <" (il-num->str (car size) 2) ">: ")))
  (initget 6)
  (setq d (getdist (strcat "\nCabinet depth, bottom to top on the plan <" (il-num->str (cadr size) 2) ">: ")))
  (list (if w (float w) (car size)) (if d (float d) (cadr size)))
)

;; A closed outline through VERTICES on the cabinet layer (on *il-layout* when set, else the current space).
(defun il-make-outline (vertices)
  (entmake (append (list '(0 . "LWPOLYLINE") '(100 . "AcDbEntity") '(8 . "E-POWR-CABN"))
                   (if *il-layout* (list (cons 410 *il-layout*)))
                   (list '(100 . "AcDbPolyline") (cons 90 (length vertices)) '(70 . 1))
                   (mapcar '(lambda (v) (list 10 (car v) (cadr v))) vertices)))
  (entlast)
)

;; (Re)place an outline cabinet's label, centred on the middle of its top edge at the symbol scale and
;; owned by the outline, so ILUPDATE follows a stretched outline. An old cabinet block has its own
;; attributes and gets none.
(defun il-tag-cabinet (ename / x box tag view)
  (if (il-cabinet-outline-p ename)
    (progn
      (setq x (il-xget ename) box (il-bbox (il-lw-vertices ename)))
      (setq *il-layout* (cdr (assoc 410 (entget ename))))
      (il-delete-tags (il-handle ename))
      (setq view (il-tag-resolve "CABINET" (il-get "tags" x) nil (il-settings)))
      (if (/= view "none")
        (progn
          (setq tag (il-insert "IL-CABTAG" (list (/ (+ (car box) (caddr box)) 2.0) (cadddr box) 0.0) (il-symbol-scale) "E-ANNO-TAGS"
                      (list (cons "TAG" (il-get "id" x)) (cons "RATING" (il-get "rating" x)) (cons "ACCESS" (il-get "access" x)))))
          (il-xset tag (list (cons "kind" "TAG") (cons "owner" (il-handle ename))))
          (il-show-tag tag "CABINET" view
                       (list (cons "id" (il-get "id" x)) (cons "rating" (il-get "rating" x)) (cons "access" (il-get "access" x)))
                       nil)
        )
      )
      (setq *il-layout* nil)
      tag
    )
  )
)

;; The entity HANDLE names, or nil when there is none or it was erased.
(defun il-live (handle / ename)
  (if (and handle (setq ename (handent handle)) (entget ename)) ename)
)

;; A tag's owner (run, room, wire or cabinet) when it still exists; anything else is itself.
(defun il-tag-owner (ename / owner)
  (if (and (= (il-kind ename) "TAG") (setq owner (il-live (il-get "owner" (il-xget ename))))) owner ename)
)

;; The cabinet ENAME is or labels, else nil.
(defun il-cabinet-of (ename)
  (if ename (setq ename (il-tag-owner ename)))
  (if (and ename (= (il-kind ename) "CABINET")) ename)
)

;; The toolkit entity picked at POINT (within the pickbox; a tag stands for its owner), or nil.
(defun il-hit (point / ss)
  (if (setq ss (ssget point (list (list -3 (list *il-app*))))) (il-tag-owner (ssname ss 0)))
)

;; The cabinet outline POINT is inside or on (the smallest one when outlines nest).
(defun il-cabinet-containing (point / tolerance best best-area vertices d size)
  (setq tolerance (il-pick-tolerance))
  (foreach ename (il-entities "CABINET")
    (if (il-cabinet-outline-p ename)
      (progn
        (setq vertices (il-lw-vertices ename) d (il-distance-to-path vertices T point) size (il-bbox-size vertices))
        (if (and (or (il-point-in-polygon point vertices) (and d (<= d tolerance)))
                 (or (null best-area) (< (* (car size) (cadr size)) best-area)))
          (setq best ename best-area (* (car size) (cadr size)))
        )
      )
    )
  )
  best
)

;; The entity of ENAMES whose reference point (il-ref-point) is nearest POINT.
(defun il-nearest (enames point / best best-distance d)
  (foreach ename enames
    (setq d (distance (il-xy (il-ref-point ename)) (il-xy point)))
    (if (or (null best-distance) (< d best-distance)) (setq best ename best-distance d))
  )
  best
)

;; The cabinet at POINT: the outline it is inside or on, else an old cabinet block within 1.5 symbol sizes.
(defun il-cabinet-near (point / near)
  (cond
    ((il-cabinet-containing point))
    ((and (setq near (il-nearest (vl-remove-if 'il-cabinet-outline-p (il-entities "CABINET")) point))
          (<= (distance (il-xy (il-ref-point near)) (il-xy point)) (* 1.5 (il-symbol-scale))))
      near)
  )
)

;; Labels and markers ILUPDATE redraws for their owner (run tags, feed and jumper markers, wire tags,
;; cabinet labels): erase the ones whose owner was erased. Returns how many.
(defun il-clear-orphan-tags (/ ss index ename owner count)
  (setq count 0)
  (if (setq ss (ssget "_X" '((0 . "INSERT") (2 . "IL-RUNTAG,IL-FEED,IL-JUMPER,IL-WIRETAG,IL-CABTAG"))))
    (progn
      (setq index 0)
      (repeat (sslength ss)
        (setq ename (ssname ss index) index (1+ index) owner (il-get "owner" (il-xget ename)))
        (if (and owner (not (il-live owner))) (progn (entdel ename) (setq count (1+ count))))
      )
    )
  )
  count
)

;; Draw the cabinet outline VERTICES, then ask its tag, rating and access note; returns the outline.
(defun il-place-cabinet (vertices / id rating note outline room)
  (setq id (il-ask-id "CABINET" "Cabinet tag" "CAB-"))
  (initget "Dry Damp Wet")
  (setq rating (getkword "\nLocation rating [Dry/Damp/Wet] <Dry>: "))
  (if (null rating) (setq rating "Dry"))
  (setq note (il-ask "Access note" ""))
  (setq outline (il-make-outline vertices) room (il-room-at (il-bbox-center vertices)))
  (il-xset outline (list (cons "kind" "CABINET") (cons "id" id) (cons "room" room) (cons "rating" rating)
                         (cons "access" note) (cons "self" (il-handle outline))))
  (il-remember-cabinet-size (il-bbox-size vertices))
  (il-tag-cabinet outline)
  (princ (strcat "\nCabinet " id ", " (il-size-text (il-bbox-size vertices)) (if room (strcat " in " room) "")
                 ". PSUs and controls placed inside it go in it (ILPSU, ILCTRL)."))
  outline
)

;; ILCAB Edit: pick a cabinet (inside it, its outline or its label), then its rating, access note and
;; size about its centre; Enter keeps each, and the id stays. An old cabinet block becomes an outline
;; centred on its insertion point (the last size drawn unless another is typed), keeping its id, room,
;; rating and access note.
(defun il-edit-cabinet (/ point cabinet x block-p size new rating note center outline)
  (setq point (getpoint "\nPick the cabinet to edit (inside it, its outline or its label): "))
  (if point
    (setq cabinet (cond ((il-cabinet-of (il-hit point))) ((il-cabinet-near point))))
  )
  (if (null cabinet)
    (if point (princ "\nNo ilLumenate cabinet there."))
    (progn
      (setq x (il-xget cabinet) block-p (not (il-cabinet-outline-p cabinet)))
      (setq center (il-ref-point cabinet) size (il-cabinet-dims cabinet))
      (princ (strcat "\nCabinet " (il-str (il-get "id" x)) ": " (il-size-text size)
                     (if block-p ". It is an old cabinet symbol and becomes an outline of this size." ".")))
      (initget "Dry Damp Wet")
      (setq rating (getkword (strcat "\nLocation rating [Dry/Damp/Wet] <" (if (il-get "rating" x) (il-get "rating" x) "Dry") ">: ")))
      (setq note (il-ask-custom-text "Access note" (il-get "access" x)))
      (setq new (il-ask-cabinet-size size))
      (setq x (il-put "access" note (il-put "rating" (cond (rating) ((il-get "rating" x)) (T "Dry")) x)))
      (cond
        (block-p
          (setq *il-layout* (cdr (assoc 410 (entget cabinet))))
          (setq outline (il-make-outline (il-rect-around center new)))
          (setq *il-layout* nil)
          (il-xset outline (il-put "self" (il-handle outline) x))
          (il-delete-tags (il-handle cabinet))
          (entdel cabinet)
          (setq cabinet outline)
        )
        (T
          (if (not (equal new size 1e-6)) (il-lw-set-vertices cabinet (il-rect-around center new)))
          (il-xset cabinet x)
        )
      )
      (if (or block-p (not (equal new size 1e-6))) (il-remember-cabinet-size new))
      (il-tag-cabinet cabinet)
      (princ (strcat "\nCabinet " (il-str (il-get "id" x)) ": " (il-size-text new) ", " (il-get "rating" x)
                     (if block-p "; the old symbol was replaced by its outline." ".")))
    )
  )
)

;; ILCAB: a cabinet outline at real size from two corners, from a typed size and its centre (Size), or
;; at the last size from its centre (Point, or Enter); then its tag, rating and access note. Edit
;; changes a placed cabinet.
(defun c:ILCAB (/ first corner size center vertices)
  (il-begin)
  (il-assets-ensure)
  (setq size (il-cabinet-size))
  (initget "Size Point Edit")
  (setq first (getpoint "\nFirst corner of the cabinet, or [Size/Point/Edit] <Point>: "))
  (cond
    ((= first "Edit") (il-edit-cabinet))
    ((= first "Size")
      (setq size (il-ask-cabinet-size size))
      (if (setq center (getpoint (strcat "\nCentre of the " (il-size-text size) " cabinet: ")))
        (setq vertices (il-rect-around center size))
      )
    )
    ((and first (listp first))
      (if (setq corner (getcorner first "\nOpposite corner: ")) (setq vertices (il-rect-corners first corner)))
    )
    (T
      (if (setq center (getpoint (strcat "\nCentre of the cabinet (" (il-size-text size) "): ")))
        (setq vertices (il-rect-around center size))
      )
    )
  )
  (cond
    ((null vertices))
    ((< (apply 'min (il-bbox-size vertices)) 1.0)
      (princ "\nA cabinet needs both sides at least 1 in. Pick opposite corners, or use Size."))
    (T (il-place-cabinet vertices))
  )
  (il-end)
)

(defun c:ILPSU (/ point id cabinet drivers names model insert)
  (il-begin)
  (il-assets-ensure)
  (if (setq point (getpoint "\nPSU location: "))
    (progn
      (setq id (il-ask-id "PSU" "PSU tag" "PS-"))
      (setq cabinet (il-cabinet-for point))
      ;; The current style's listed power supplies first.
      (setq drivers (if (il-catalog) (il-drivers-for-style (il-catalog) (il-style-by-id *il-style*))))
      (setq names (cons "Choose in the System Designer"
                        (mapcar '(lambda (d) (strcat (il-str (il-j d "code")) "  "
                                                     (if (il-number (il-j d "rated_w")) (strcat (il-num->str (il-number (il-j d "rated_w")) 0) " W") "rating unknown")))
                                drivers)))
      (setq model (il-choose "Model (optional; the System Designer sizes and assigns)" names 1))
      (if (= model "Choose in the System Designer") (setq model nil) (if model (setq model (car (il-split model "  ")))))
      (setq insert (il-insert "IL-PSUTAG" point (il-symbol-scale) "E-POWR-EQPM" (list (cons "TAG" id) (cons "MODEL" model))))
      (il-xset insert (list (cons "kind" "PSU") (cons "id" id)
                            (cons "cabinet" (if cabinet (il-get "id" (il-xget cabinet))))
                            (cons "item_code" model) (cons "self" (il-handle insert))))
      (princ (strcat "\nPSU " id (if cabinet (strcat " in " (il-get "id" (il-xget cabinet))) "") ". Connect runs with ILCONNECT."))
    )
  )
  (il-end)
)

;; Put the runs ENAMES on PSU, taking them off any other: a run has one supply. Returns the moves as text.
(defun il-feed-runs (psu enames / x runs cabinet id other-runs others moved)
  (setq x (il-xget psu) runs (il-id-list (il-get "runs" x)) cabinet (il-get "cabinet" x))
  (foreach ename enames
    (setq id (il-get "id" (il-xget ename)))
    (if (not (member id runs)) (setq runs (append runs (list id))))
    (if cabinet (il-xupdate ename (list (cons "cabinet" cabinet))))
    (foreach other (il-entities "PSU")
      (if (and (not (equal other psu)) (member id (setq other-runs (il-id-list (il-get "runs" (il-xget other))))))
        (progn
          (il-xupdate other (list (cons "runs" (il-join (vl-remove id other-runs) ","))))
          (setq moved (cons (strcat id " from " (il-get "id" (il-xget other))) moved))
          (if (not (member other others)) (setq others (cons other others)))
        )
      )
    )
  )
  (il-xupdate psu (list (cons "runs" (il-join runs ","))))
  (foreach other (cons psu others) (il-update-psu-tag other))
  (reverse moved)
)

(defun c:ILCONNECT (/ picked psu x runs action enames id moved)
  (il-begin)
  (if (and (setq picked (entsel "\nPick the PSU: ")) (= (il-kind (setq psu (car picked))) "PSU"))
    (progn
      (setq x (il-xget psu) runs (il-id-list (il-get "runs" x)))
      (initget "Add Remove")
      (setq action (getkword (strcat "\n" (il-get "id" x) " feeds " (if runs (il-join runs ", ") "nothing yet") ". [Add runs/Remove runs] <Add>: ")))
      (setq enames (vl-remove-if-not '(lambda (e) (il-get "id" (il-xget e)))
                                     (il-select-runs (if (= action "Remove") "\nSelect the runs to take off it." "\nSelect the runs it feeds."))))
      (if enames
        (progn
          (if (= action "Remove")
            (progn
              (foreach ename enames (setq id (il-get "id" (il-xget ename)) runs (vl-remove id runs)))
              (il-xupdate psu (list (cons "runs" (il-join runs ","))))
              (il-update-psu-tag psu)
            )
            (setq moved (il-feed-runs psu enames))
          )
          (setq runs (il-id-list (il-get "runs" (il-xget psu))))
          (princ (strcat "\n" (il-get "id" x) " feeds " (if runs (il-join runs ", ") "nothing") "."))
          (if moved (princ (strcat "\nMoved " (il-join moved ", ") ".")))
        )
      )
    )
    (princ "\nThat is not an ilLumenate PSU.")
  )
  (il-end)
)

;; The id of ENAME when a wire can end there (a tag stands for its owner: a cabinet label is the cabinet).
(defun il-end-id (ename / kind)
  (setq ename (il-tag-owner ename) kind (il-kind ename))
  (if (member kind *il-end-kinds*) (il-get "id" (il-xget ename)))
)

;; The kinds of object a wire can end at.
(setq *il-end-kinds* '("RUN" "PSU" "CABINET" "CONTROL" "FIXTURE"))

;; The object a wire end ID names, or nil.
(defun il-find-end (id / found)
  (foreach kind *il-end-kinds* (if (null found) (setq found (il-find-id kind id))))
  found
)

;; The outline of a toolkit symbol ENAME where it is drawn (its block's first closed line): four corners,
;; or nil for a block without one.
(defun il-symbol-outline (ename / data box points result)
  (setq data (entget ename) box (il-block-data (cdr (assoc 2 data))))
  (foreach item (cddr box) (if (and (null points) (= (car item) "PLINE")) (setq points (cadr item))))
  (while points
    (setq result (cons (il-attdef-point (cdr (assoc 10 data)) (cdr (assoc 41 data)) (if (numberp (cdr (assoc 50 data))) (cdr (assoc 50 data)) 0.0)
                                        (list nil nil (car points) (cadr points)))
                       result)
          points (cddr points))
  )
  (reverse result)
)

;; True when POINT is inside OUTLINE or on it (nil OUTLINE: never).
(defun il-in-outline-p (point outline)
  (and outline (or (il-point-in-polygon point outline) (<= (il-distance-to-path outline T point) *il-snap-tolerance*)))
)

;; The PSU, control or fixture whose symbol covers POINT (a fixture: whose insertion point is there). A
;; pick finds only the top object, so this finds the ones under the wires that already end at them.
(defun il-symbol-at (point / found)
  (foreach kind '("PSU" "CONTROL" "FIXTURE")
    (foreach ename (if found nil (il-entities kind))
      (if (or (il-in-outline-p point (il-symbol-outline ename))
              (<= (distance (il-xy (il-ref-point ename)) (il-xy point)) (il-pick-tolerance)))
        (setq found ename)
      )
    )
  )
  found
)

;; The wire end at POINT: the PSU, cabinet, control, fixture or run (or its tag) picked there, else a run
;; within the pickbox, else the symbol the point is on, else the cabinet it is inside.
(defun il-end-at (point / hit id)
  (cond
    ((and (setq hit (il-hit point)) (setq id (il-end-id hit))) id)
    ((setq hit (il-run-at point)) (il-get "id" (il-xget hit)))
    ((setq hit (il-symbol-at point)) (il-get "id" (il-xget hit)))
    ((setq hit (il-cabinet-near point)) (il-get "id" (il-xget hit)))
  )
)

;; The kind of wire to draw; Enter takes DEFAULT ("lv", "line" or "data").
(defun il-ask-wire-kind (default / kind)
  (initget "Lv Line Data")
  (setq kind (getkword (strcat "\nWire [Lv class 2/Line voltage/Data] <" (cdr (assoc default '(("lv" . "Lv") ("line" . "Line") ("data" . "Data")))) ">: ")))
  (if kind (strcase kind T) default)
)

(defun il-wire-layer (kind)
  (cond ((= kind "line") "E-POWR-WIRE-LINE") ((= kind "data") "E-LITE-DATA") (T "E-LITE-WIRE-CL2"))
)

;; Make the polyline ENAME a wire of KIND from FROM to TO (ids); returns its id. Tag it with il-tag-wire.
(defun il-record-wire (ename from to kind / id)
  (setq id (il-next-id "WIRE" "W-"))
  (il-xset ename (list (cons "kind" "WIRE") (cons "id" id) (cons "from" from) (cons "to" to) (cons "wire" kind) (cons "self" (il-handle ename))))
  id
)

(defun c:ILWIRE (/ from to kind before ename id wire-length)
  (il-begin)
  (il-assets-ensure)
  (if (setq from (il-pick-end "\nWhere the wire starts: a PSU, control, fixture or run, or in a cabinet (object snaps work): "))
    (progn
      (setq kind (il-ask-wire-kind "lv"))
      (setvar "CLAYER" (il-wire-layer kind))
      (princ "\nDraw the wire's path. Press Enter to finish.")
      (setq before (entlast))
      (command "_.PLINE")
      (while (> (getvar "CMDACTIVE") 0) (command pause))
      (setq ename (entlast))
      (cond
        ((or (equal before ename) (/= (cdr (assoc 0 (entget ename))) "LWPOLYLINE")) (princ "\nNo wire drawn."))
        ((null (setq to (il-pick-end "\nWhere the wire ends: a PSU, control, fixture or run, or in a cabinet (object snaps work): ")))
          (princ "\nThe path is drawn but not recorded as a wire. Erase it, or run ILWIRE again and draw over it."))
        (T
          (setq id (il-record-wire ename from to kind))
          (setq wire-length (il-get "length_in" (il-path-length (il-lw-vertices ename) nil)))
          (il-tag-wire ename)
          (princ (strcat "\n" id ": " from " to " to ", " (il-wire-feet wire-length) " ft path (slack and waste are added in the System Designer)."))
        )
      )
    )
    (princ "\nPick a PSU, cabinet, control, fixture or run.")
  )
  (il-end)
)

;; --- ILROUTE: parallel wires on a shared path (geometry in il-route.lsp) ---
;;
;; Every wire is its own polyline with the XData, layer and tag ILWIRE gives it, so grips, ILUPDATE,
;; ILCHECK, ILTAGS and ILQUOTE treat both the same. Settings are kept in the drawing (route_...).

;; Center-to-center spacing in drawing inches: the drawing's own, else 1/8 inch on paper.
(defun il-route-spacing (/ value)
  (setq value (il-number (il-setting "route_spacing_in")))
  (float (if (and value (> value 0)) value (* 0.125 (il-symbol-scale))))
)

;; Radius of the tightest corner; 0.0 for square corners.
(defun il-route-radius (/ value)
  (setq value (il-number (il-setting "route_radius_in")))
  (if (and value (> value 0)) (float value) 0.0)
)

(defun il-route-settings-text ()
  (strcat (il-num->str (il-route-spacing) 2) " in apart, "
          (cond ((= (il-setting "route_direction") "h") "horizontal first") ((= (il-setting "route_direction") "v") "vertical first")
                (T "direction chosen for the fewest crossings"))
          ", " (if (> (il-route-radius) 0) (strcat "corners rounded to " (il-num->str (il-route-radius) 2) " in") "square corners")
          (if (= (il-setting "route_leave") "end") ", leaving the path after its last corner" ""))
)

;; One setting of the route: MESSAGE with KEYWORDS ((keyword . stored) ...); Enter keeps the current one.
(defun il-ask-route-word (key message keywords / answer current)
  (foreach pair keywords (if (= (cdr pair) (il-str (il-setting key))) (setq current (car pair))))
  (if (null current) (setq current (car (car keywords))))
  (initget (il-join (mapcar 'car keywords) " "))
  (setq answer (getkword (strcat "\n" message " [" (il-join (mapcar 'car keywords) "/") "] <" current ">: ")))
  (il-set-setting key (cdr (assoc (if answer answer current) keywords)))
)

(defun il-ask-route-settings (/ value)
  (initget 6)
  (if (setq value (getdist (strcat "\nSpace between wires, center to center <" (il-num->str (il-route-spacing) 2) ">: ")))
    (il-set-setting "route_spacing_in" value)
  )
  (il-ask-route-word "route_direction" "Direction wires run along the fixtures before turning to them" '(("Auto" . "auto") ("Horizontal" . "h") ("Vertical" . "v")))
  (initget "Square Rounded")
  (setq value (getkword (strcat "\nCorners [Square/Rounded] <" (if (> (il-route-radius) 0) "Rounded" "Square") ">: ")))
  (if (null value) (setq value (if (> (il-route-radius) 0) "Rounded" "Square")))
  (if (= value "Square")
    (il-set-setting "route_radius_in" 0)
    (progn
      (initget 6)
      (setq value (getdist (strcat "\nRadius of the tightest corner <" (il-num->str (if (> (il-route-radius) 0) (il-route-radius) (il-route-spacing)) 2) ">: ")))
      (il-set-setting "route_radius_in" (cond (value) ((> (il-route-radius) 0) (il-route-radius)) (T (il-route-spacing))))
    )
  )
  (il-ask-route-word "route_leave" "Wires leave the shared path nearest their fixture, or only after the path's end" '(("Nearest" . "nearest") ("End" . "end")))
  (princ (strcat "\nWires: " (il-route-settings-text) "."))
)

;; Where wires connect to ENAME: a run's feed (both ends when double-end fed), the middle of a PSU or
;; control symbol, a fixture's insertion point, a cabinet's center.
(defun il-connect-points (ename / outline)
  (cond
    ((= (il-kind ename) "RUN") (il-feed-points (il-run-from-entity ename)))
    ((and (member (il-kind ename) '("PSU" "CONTROL")) (setq outline (il-symbol-outline ename))) (list (il-xy (il-centroid outline))))
    (T (list (il-xy (il-ref-point ename))))
  )
)

;; The outline wires can start side by side on: a cabinet's, or a PSU's or control's symbol; else nil.
(defun il-end-outline (ename)
  (cond
    ((null ename) nil)
    ((= (cdr (assoc 0 (entget ename))) "INSERT") (il-symbol-outline ename))
    ((= (il-kind ename) "CABINET") (il-lw-vertices ename))
  )
)

;; Where a wire that ended at POINT on ENAME ends now: POINT while ENAME is still there, else (it was
;; moved) the nearest of its connection points.
(defun il-end-point (ename point / best)
  (cond
    ((or (null ename) (il-in-outline-p point (il-end-outline ename))
         (and (= (il-kind ename) "RUN") (<= (il-distance-to-path (il-lw-vertices ename) (il-lw-closed ename) point) *il-snap-tolerance*)))
      (il-xy point))
    (T
      (foreach place (il-connect-points ename)
        (if (or (null best) (< (distance place (il-xy point)) (distance best (il-xy point)))) (setq best place))
      )
      best)
  )
)

;; The id at the other end of a wire (XData X) that ends at HOME, or nil.
(defun il-wire-far-id (x home)
  (cond ((= (il-get "from" x) home) (il-get "to" x)) ((= (il-get "to" x) home) (il-get "from" x)))
)

;; What selection SS adds to a route from HOME (an id): ((id point wire-or-nil) ...) by id. A selected
;; wire of HOME is routed again and keeps its id; an object HOME already has a KIND wire to is left out
;; and named. PSUs are left out of low-voltage wires from a PSU, so a window can cover them.
(defun il-route-ends (ss home kind / index ename x far vertices picked ends wired skipped)
  (setq index 0)
  (if ss
    (repeat (sslength ss)
      (setq ename (il-tag-owner (ssname ss index)) index (1+ index))
      (if (not (member ename picked)) (setq picked (cons ename picked)))
    )
  )
  (foreach ename (il-entities "WIRE")
    (setq x (il-xget ename))
    (if (setq far (il-wire-far-id x home))
      (progn
        (if (member ename picked)
          (setq vertices (il-lw-vertices ename)
                ends (cons (list far (il-end-point (il-find-end far) (if (= (il-get "from" x) home) (last vertices) (car vertices))) ename) ends))
        )
        (if (or (member ename picked) (= (il-get "wire" x) kind)) (setq wired (cons far wired)))
      )
    )
  )
  (foreach ename picked
    (setq x (il-xget ename))
    (cond
      ((or (not (member (il-get "kind" x) '("RUN" "PSU" "CONTROL" "FIXTURE"))) (= (il-get "id" x) home)))
      ((and (= (il-get "kind" x) "PSU") (= kind "lv") (il-find-id "PSU" home)))
      ((member (il-get "id" x) wired)
        (if (not (assoc (il-get "id" x) ends)) (setq skipped (cons (il-get "id" x) skipped))))
      ((il-get "id" x)
        (foreach place (il-connect-points ename) (setq ends (cons (list (il-get "id" x) place nil) ends))))
    )
  )
  (if skipped
    (princ (strcat "\nAlready wired to " home ": " (il-join (vl-sort skipped 'il-id-less) ", ") " (select the wires too to route them again)."))
  )
  (vl-sort (reverse ends) '(lambda (a b) (il-id-less (il-str (car a)) (il-str (car b)))))
)

;; Connection points picked one at a time (object snaps work), each exactly where it is picked.
(defun il-pick-route-ends (home / point id done ends)
  (while (not done)
    (setq point (getpoint (strcat "\n" (if ends "Next connection point, or press Enter when done: "
                                                "Exact connection point on a run, fixture, control or PSU, or in a cabinet (object snaps work): "))))
    (cond
      ((null point) (setq done T))
      ((null (setq id (il-end-at point))) (princ "\nNo run, fixture, control, PSU or cabinet there; pick again."))
      ((= id home) (princ (strcat "\nThat is " home ", where the wires start; pick another.")))
      (T (setq ends (cons (list id (il-xy point) nil) ends)) (princ (strcat "\n  " id)))
    )
  )
  (reverse ends)
)

;; The corners of the shared path, from HOME on; Enter ends it (none: straight to the connections).
(defun il-pick-route-corners (home / point done corners)
  (while (not done)
    (if corners (initget "Undo"))
    (setq point (getpoint (if corners (car corners) home)
                          (if corners
                            "\nNext corner, [Undo], or press Enter when the path is done: "
                            "\nFirst corner of the shared path (to lead the wires round walls), or press Enter for none: ")))
    (cond
      ((null point) (setq done T))
      ((= point "Undo") (setq corners (cdr corners)))
      (T (setq corners (cons point corners)))
    )
  )
  (reverse corners)
)

;; A new polyline through VERTICES ((x y bulge) ...) on LAYER, in the current space.
(defun il-make-path (vertices layer)
  (entmake (append (list '(0 . "LWPOLYLINE") '(100 . "AcDbEntity") (cons 8 layer) '(100 . "AcDbPolyline")
                         (cons 90 (length vertices)) '(70 . 0))
                   (apply 'append (mapcar '(lambda (v) (list (list 10 (car v) (cadr v)) (cons 42 (il-bulge v)))) vertices))))
  (entlast)
)

;; Draw ROUTE (il-route's result) from HOME, an id at POINT, to ENDS; wires being routed again are
;; redrawn in place. Wires start side by side when they all fit on the home symbol or in its cabinet,
;; else each starts at POINT itself. Returns the wire entities in order.
(defun il-draw-route (route home point ends kind radius / wires outline meet end vertices ename result)
  (setq wires (il-get "wires" route) outline (il-end-outline (il-find-end home)))
  (setq meet (vl-some '(lambda (w) (not (or (il-same-point (car (il-get "corners" w)) point *il-snap-tolerance*)
                                            (il-in-outline-p (car (il-get "corners" w)) outline))))
                      wires))
  (setq *il-tag-index* (il-tag-index))
  (foreach wire wires
    (setq end (nth (il-get "index" wire) ends) ename (caddr end))
    (setq vertices (il-route-round (if meet (il-route-meet (il-get "corners" wire) point radius) (il-get "corners" wire))))
    (if ename
      (progn
        (il-lw-set-vertices ename (if (= (il-get "from" (il-xget ename)) home) vertices (il-reverse-vertices vertices)))
        (il-delete-tags (il-handle ename))
      )
      (il-record-wire (setq ename (il-make-path vertices (il-wire-layer kind))) home (car end) kind)
    )
    (il-tag-wire-at ename (il-get "tag" wire))
    (setq result (cons ename result))
  )
  (setq *il-tag-index* nil)
  (reverse result)
)

;; Lengths of the wires just routed, one by one and together, and of every wire at HOME.
(defun il-list-route (wires home / x inches total all)
  (setq total 0.0 all 0.0)
  (foreach ename wires
    (setq x (il-xget ename) inches (il-get "length_in" (il-path-length (il-lw-vertices ename) nil)) total (+ total inches))
    (princ (strcat "\n  " (il-get "id" x) ": " (il-get "from" x) " to " (il-get "to" x) ", " (il-wire-feet inches) " ft"))
  )
  (princ (strcat "\n" (itoa (length wires)) (if (cdr wires) " wires, " " wire, ") (il-wire-feet total) " ft of path"))
  (foreach ename (il-entities "WIRE")
    (if (and (not (member ename wires)) (il-wire-far-id (il-xget ename) home))
      (setq all (+ all (il-get "length_in" (il-path-length (il-lw-vertices ename) nil))))
    )
  )
  (if (> all 0) (princ (strcat "; " (il-wire-feet (+ all total)) " ft with the other wires at " home)))
  (princ " (slack and waste are added in the System Designer).")
)

;; Runs just wired from a PSU that does not feed them yet: offer to connect them (as ILCONNECT does).
(defun il-offer-connect (home ends / psu fed enames ename moves answer)
  (if (setq psu (il-find-id "PSU" home))
    (progn
      (setq fed (il-id-list (il-get "runs" (il-xget psu))))
      (foreach end ends
        (if (and (not (member (car end) fed)) (setq ename (il-find-id "RUN" (car end))) (not (member ename enames)))
          (setq enames (append enames (list ename)))
        )
      )
      (if enames
        (progn
          (foreach other (il-entities "PSU")
            (foreach ename enames
              (if (and (not (equal other psu)) (member (il-get "id" (il-xget ename)) (il-id-list (il-get "runs" (il-xget other)))))
                (setq moves (append moves (list (strcat (il-get "id" (il-xget ename)) " from " (il-get "id" (il-xget other))))))
              )
            )
          )
          (initget "Yes No")
          (setq answer (getkword (strcat "\nConnect " (il-join (mapcar '(lambda (e) (il-get "id" (il-xget e))) enames) ", ") " to " home " too"
                                         (if moves (strcat ", moving " (il-join moves ", ")) "") "? [Yes/No] <Yes>: ")))
          (if (/= answer "No")
            (progn (il-feed-runs psu enames) (princ (strcat "\n" home " feeds " (il-join (il-id-list (il-get "runs" (il-xget psu))) ", ") ".")))
          )
        )
      )
    )
  )
)

;; ILROUTE Lengths: every wire in the drawing (ILWIRE's too) with totals, printed and as a table.
(defun il-wire-schedule (/ model rows point scale stacked)
  (setq model (il-model) rows (il-wire-rows model))
  (if (null (il-get "wires" model))
    (princ "\nNo wires in the drawing yet (ILROUTE, ILWIRE).")
    (progn
      (foreach row (cdr rows)
        (princ (strcat "\n  " (il-join (vl-remove "" (list (car row) (cadr row) (if (/= (cadr row) "") "to" "") (caddr row) (cadddr row) (strcat (nth 4 row) " ft"))) "  ")))
      )
      (setq stacked (vl-remove-if-not '(lambda (run) (> (il-run-copies run) 1)) (il-get "runs" model)))
      (if (vl-some '(lambda (run) (vl-some '(lambda (w) (member (il-get "id" run) (list (il-get "from" w) (il-get "to" w)))) (il-get "wires" model))) stacked)
        (princ "\nA wire to a stacked run (ILSTACK) is counted once, not once per copy.")
      )
      (if (setq point (getpoint "\nTop-left corner for the wire schedule (Enter to skip): "))
        (progn
          (setq scale (if (il-paper-space-p) 1.0 (il-symbol-scale)))
          (il-table point rows (mapcar '(lambda (w) (* w scale)) '(0.8 1.4 1.4 1.8 0.9)) (* 0.09375 scale))
        )
      )
    )
  )
)

;; Wire many runs, fixtures, controls or PSUs back to one place: evenly spaced parallel wires along a
;; shared path of horizontal and vertical legs, each its own wire. Selecting wires already there routes
;; them again (after a move, or with other settings).
(defun c:ILROUTE (/ point home kind ss ends corners route wires done)
  (il-begin)
  (il-assets-ensure)
  (princ (strcat "\nWires: " (il-route-settings-text) "."))
  (while (not done)
    (initget "Settings Lengths")
    (setq point (getpoint "\nWhere the wires start: a PSU, control, fixture or run, or in a cabinet (object snaps work), or [Settings/Lengths]: "))
    (cond
      ((null point) (setq done T))
      ((= point "Settings") (il-ask-route-settings))
      ((= point "Lengths") (il-wire-schedule) (setq done T))
      ((setq home (il-end-at point)) (setq done T))
      (T (princ "\nNo PSU, cabinet, control, fixture or run there; pick again, or press Enter to stop."))
    )
  )
  (if home
    (progn
      (setq kind (il-ask-wire-kind (if (assoc (il-setting "route_kind") *il-wire-kinds*) (il-setting "route_kind") "lv")))
      (il-set-setting "route_kind" kind)
      (princ (strcat "\nSelect the runs, fixtures and controls to wire to " home " (or its wires, to route them again), or press Enter to pick exact points."))
      (setq ends (if (setq ss (ssget (list (list -3 (list *il-app*))))) (il-route-ends ss home kind) (il-pick-route-ends home)))
      (if (null ends)
        (princ "\nNothing to wire; nothing was drawn.")
        (progn
          (princ (strcat "\n" (itoa (length ends)) (if (cdr ends) " connections." " connection.")))
          (setq corners (il-pick-route-corners point))
          (setq route (il-route (il-xy point) corners (mapcar 'cadr ends) (il-route-spacing) (il-route-radius) (il-setting "route_direction") (il-setting "route_leave")))
          (setq wires (il-draw-route route home (il-xy point) ends kind (il-route-radius)))
          (il-list-route wires home)
          (if (> (il-get "clashes" route) 0)
            (princ (strcat "\n" (itoa (il-get "clashes" route)) " places where wires cross or run over a connection point. Undo and add a corner, or change the direction or spacing (ILROUTE Settings)."))
          )
          (if (= kind "lv") (il-offer-connect home ends))
        )
      )
    )
  )
  (il-end)
)

;; The cabinet a PSU or control at POINT goes in: the cabinet outline it is inside (or on), else an old
;; cabinet block within 1.5 symbol sizes, else the one picked (outline or label; Enter for none).
(defun il-cabinet-for (point / picked)
  (cond
    ((il-cabinet-near point))
    ((il-entities "CABINET")
      (setq picked (entsel "\nNot in a cabinet. Pick the cabinet it goes in (outline or label), or press Enter for none: "))
      (if picked (il-cabinet-of (car picked))))
  )
)

;; A point where a wire ends (object snaps work; inside a cabinet outline is that cabinet); Enter stops.
;; Returns the id there.
(defun il-pick-end (message / point id done)
  (while (not done)
    (setq point (getpoint message))
    (cond
      ((null point) (setq done T))
      ((setq id (il-end-at point)) (setq done T))
      (T (princ "\nNo PSU, cabinet, control, fixture or run there; pick again, or press Enter to stop."))
    )
  )
  id
)

;; Tag wire ENAME (or update its tag); a new tag goes halfway along it.
(defun il-tag-wire (ename) (il-tag-wire-at ename nil))

;; The same, with a new tag at POINT (nil: halfway along the wire).
(defun il-tag-wire-at (ename point / x wire-length text tags view values legacy)
  (setq x (il-xget ename) wire-length (il-get "length_in" (il-path-length (il-lw-vertices ename) nil)))
  (setq text (strcat (il-num->str (/ wire-length 12.0) 1) "'") tags (il-owned-tags (il-handle ename)))
  (setq view (il-tag-resolve "WIRE" (il-get "tags" x) nil (il-settings))
        values (list (cons "id" (il-get "id" x)) (cons "length" text))
        legacy (list (cons "TAG" (il-get "id" x)) (cons "LENGTH" text)))
  (cond
    ((= view "none") (il-delete-tags (il-handle ename)))
    (tags (foreach tag tags (il-show-tag tag "WIRE" view values legacy)))
    (T
      (setq *il-layout* (cdr (assoc 410 (entget ename))))
      (setq tags (il-insert "IL-WIRETAG" (if point point (il-path-point (il-lw-vertices ename) 0.5)) (il-symbol-scale) "E-ANNO-TAGS" legacy))
      (il-xset tags (list (cons "kind" "TAG") (cons "owner" (il-handle ename))))
      (il-show-tag tags "WIRE" view values nil)
      (setq *il-layout* nil)
    )
  )
)

(defun il-update-psu-tag-in (psu model / x loads hint driver result text)
  (setq x (il-xget psu))
  (foreach run (il-get "runs" model)
    (if (member (il-get "id" run) (if (il-get "runs" x) (il-split (il-get "runs" x) ",")))
      (if (il-get "watts" (setq hint (il-run-hint run (il-model-style model (il-get "style" run)) (il-catalog))))
        (setq loads (cons (il-copies-load (il-get "watts" hint) run) loads))
      )
    )
  )
  (foreach item (if (il-catalog) (il-items (il-j (il-catalog) "drivers")))
    (if (= (il-j item "code") (il-get "item_code" x)) (setq driver item))
  )
  (if (and driver (il-number (il-j driver "rated_w")))
    (progn
      (setq result (il-psu-load loads (il-number (il-j driver "rated_w")) (il-j driver "usable_load_factor")))
      (setq text (strcat (il-num->str (il-get "total_w" result) 1) " W  " (il-num->str (il-get "pct_of_usable" result) 0) "%"))
    )
    (setq text (strcat (il-num->str (il-sum loads) 1) " W"))
  )
  ;; The PSU tag is the PSU itself: a "none" view blanks it.
  (il-show-tag psu "PSU" (il-tag-resolve "PSU" (il-get "tags" x) nil (il-settings))
               (list (cons "id" (il-get "id" x)) (cons "load" text) (cons "model" (il-get "item_code" x)))
               (list (cons "TAG" (il-get "id" x)) (cons "LOAD" text) (cons "MODEL" (il-str (il-get "item_code" x)))))
)

(defun il-rooms-index ()
  (mapcar '(lambda (ename) (cons (il-get "id" (il-xget ename)) (cons (il-get "name" (il-xget ename)) (il-lw-vertices ename))))
          (il-entities "ROOM"))
)

(defun il-room-in (rooms point / found)
  (foreach room rooms
    (if (and (null found) (il-point-in-polygon point (cddr room))) (setq found room))
  )
  found
)

(defun il-prune-links (/ ids x kept zones changed)
  (setq ids (mapcar '(lambda (e) (il-get "id" (il-xget e))) (il-entities "RUN")))
  (foreach psu (il-entities "PSU")
    (setq x (il-xget psu))
    (if (il-get "runs" x)
      (progn
        (setq kept (vl-remove-if-not '(lambda (id) (member id ids)) (il-split (il-get "runs" x) ",")))
        (if (/= (length kept) (length (il-split (il-get "runs" x) ","))) (il-xupdate psu (list (cons "runs" (il-join kept ",")))))
      )
    )
  )
  (foreach group (il-entities "GROUP")
    (setq x (il-xget group))
    (if (il-get "runs" x)
      (progn
        (setq kept (vl-remove-if-not '(lambda (id) (member id ids)) (il-id-list (il-get "runs" x))))
        (if (/= (length kept) (length (il-id-list (il-get "runs" x)))) (il-xupdate group (list (cons "runs" (if kept (il-join kept ","))))))
      )
    )
  )
  (setq zones (mapcar '(lambda (zone / runs)
                         (setq runs (il-items (il-j zone "runs")))
                         (if (vl-some '(lambda (id) (not (member id ids))) runs) (setq changed T))
                         (il-jset zone "runs" (il-arr (vl-remove-if-not '(lambda (id) (member id ids)) runs))))
                      (il-zones)))
  (if changed (il-store-json "ZONES" (il-arr zones)))
)

(defun il-worst-severity (issues ref overrides / worst)
  (foreach issue issues
    (if (and (= (il-get "ref" issue) ref) (not (il-overridden-p issue overrides)))
      (cond
        ((= (il-get "severity" issue) "error") (setq worst "error"))
        ((and (= (il-get "severity" issue) "warning") (/= worst "error")) (setq worst "warning"))
      )
    )
  )
  worst
)

(defun il-next-zone-id (zones / number)
  (setq number 1)
  (while (vl-some '(lambda (z) (= (il-j z "id") (strcat "ZN-" (itoa number)))) zones) (setq number (1+ number)))
  (strcat "ZN-" (itoa number))
)

(defun il-num-text (value digits) (if (il-number value) (il-num->str (il-number value) digits) ""))

;; --- Other lines and overrides ----------------------------------------------------------------

(defun c:ILOTHER (/ others fixture-type old action qty holders answers)
  (il-begin)
  (setq others (il-items (il-fetch-json "OTHERS")))
  (if others
    (princ (strcat "\nOther-manufacturer lines: " (il-join (mapcar '(lambda (o) (strcat (il-str (il-j o "fixture_type")) " x" (il-str (il-j o "qty")))) others) ", ")))
  )
  (setq fixture-type (il-trim (il-ask "Schedule Type of the other manufacturer's fixture" "X1")))
  ;; One code space: an other line's Type is not a run's, group's or fixture type's.
  (setq holders (vl-remove "an other line" (il-code-holders (il-model) fixture-type))
        old (car (vl-remove-if-not '(lambda (o) (= (il-code-key (il-j o "fixture_type")) (il-code-key fixture-type))) others)))
  (cond
    ((= fixture-type "") (princ "\nNo Type given; nothing changed."))
    ((> (strlen fixture-type) 140) (princ "\nA Type is at most 140 characters; nothing changed."))
    (holders
      (princ (strcat "\n" fixture-type " is already used by " (il-join holders " and ")
                     ". An other line needs its own Type (a placed fixture type is counted from the drawing: ILTYPE).")))
    (T
      (if old
        (progn
          (initget "Replace Delete")
          (setq action (getkword (strcat "\n" fixture-type " is already in this drawing. [Replace/Delete] <Replace>: ")))
        )
      )
      (setq others (vl-remove-if '(lambda (o) (equal o old)) others))
      (if (= action "Delete")
        (princ (strcat "\n" fixture-type " removed."))
        (progn
          (initget (if old 6 7))
          (setq qty (getint (strcat "\nQuantity" (if old (strcat " <" (il-str (il-j old "qty")) ">") "") ": ")))
          (if (null qty) (setq qty (il-j old "qty")))
          (setq answers (il-ask-fields (il-other-defaults old) *il-other-ask-keys* (il-catalog) nil))
          (setq others (append others (list (il-other-line (if old (il-j old "fixture_type") fixture-type) qty old answers))))
        )
      )
      (il-store-json "OTHERS" (il-arr others))
      (princ (strcat "\n" (itoa (length others)) " other-manufacturer lines in this drawing."))
    )
  )
  (il-end)
)

(defun il-overrides () (il-items (il-fetch-json "OVERRIDES")))

(defun il-add-override (code ref note / kept)
  (foreach item (il-overrides)
    (if (not (and (= (il-j item "code") code) (= (il-j item "ref") ref))) (setq kept (cons item kept)))
  )
  (il-store-json "OVERRIDES" (il-arr (cons (il-obj (list (cons "code" code) (cons "ref" ref) (cons "note" note))) (reverse kept))))
)

(defun c:ILOVERRIDE (/ issues names choice issue note overrides action)
  (il-begin)
  (setq overrides (il-overrides))
  (if overrides
    (progn
      (initget "Add Remove")
      (setq action (getkword (strcat "\n" (itoa (length overrides)) " checks are overridden. [Add an override/Remove one] <Add>: ")))
    )
  )
  (if (= action "Remove")
    (progn
      (setq names (mapcar '(lambda (o) (strcat (il-str (il-j o "code")) " " (il-str (il-j o "ref")) ": " (il-str (il-j o "note")))) overrides))
      (if (setq choice (il-choose "Remove which override" names nil))
        (progn
          (setq issue (nth (vl-position choice names) overrides))
          (il-store-json "OVERRIDES" (il-arr (vl-remove-if '(lambda (o) (and (= (il-j o "code") (il-j issue "code")) (= (il-j o "ref") (il-j issue "ref")))) overrides)))
          (princ "\nOverride removed.")
        )
      )
    )
    (progn
      (il-update-all nil)
      (setq issues (vl-remove-if '(lambda (i) (or (= (il-get "severity" i) "info") (il-overridden-p i (il-get "overrides" (il-model)))))
                                 (il-check (il-model) (il-catalog) (il-today))))
      (if (null issues)
        (princ "\nNothing to override: no open errors or warnings.")
        (progn
          (setq names (mapcar '(lambda (i) (strcat (il-get "code" i) " " (il-str (il-get "ref" i)) ": " (il-get "text" i))) issues))
          (if (setq choice (il-choose "Override which check" names nil))
            (progn
              (setq issue (nth (vl-position choice names) issues) note (il-trim (il-ask "Reason (kept with the quote)" "")))
              (if (>= (strlen note) 3)
                (progn (il-add-override (il-get "code" issue) (il-get "ref" issue) note) (princ "\nOverride recorded."))
                (princ "\nGive a reason of at least 3 characters.")
              )
            )
          )
        )
      )
    )
  )
  (il-end)
)

;; --- Model, ILUPDATE, ILCHECK ------------------------------------------------------------------

(defun il-rev (/ value)
  (setq value (il-number (il-setting "rev")))
  (if value (fix value) 0)
)

(defun il-model (/ runs rooms cabinets psus wires controls x drawing groups)
  (foreach ename (il-entities "ROOM")
    (setq x (il-xget ename))
    (setq rooms (cons (list (cons "id" (il-get "id" x)) (cons "name" (il-get "name" x)) (cons "level" (il-get "level" x)) (cons "env" (il-get "env" x))
                            (cons "layout" (cdr (assoc 410 (entget ename)))))
                      rooms))
  )
  (foreach ename (il-entities "RUN") (setq runs (cons (il-run-from-entity ename) runs)))
  (foreach ename (il-entities "GROUP") (setq groups (cons (il-group-from-entity ename) groups)))
  (foreach ename (il-entities "CABINET")
    (setq x (il-xget ename))
    (setq cabinets (cons (list (cons "id" (il-get "id" x)) (cons "room" (il-get "room" x)) (cons "location_rating" (il-get "rating" x)) (cons "access_note" (il-get "access" x))) cabinets))
  )
  (foreach ename (il-entities "PSU")
    (setq x (il-xget ename))
    (setq psus (cons (list (cons "id" (il-get "id" x)) (cons "cabinet" (il-get "cabinet" x)) (cons "item_code" (il-get "item_code" x))
                           (cons "runs" (if (il-get "runs" x) (il-split (il-get "runs" x) ","))))
                     psus))
  )
  (foreach ename (il-entities "WIRE")
    (setq x (il-xget ename))
    (setq wires (cons (list (cons "id" (il-get "id" x)) (cons "from" (il-get "from" x)) (cons "to" (il-get "to" x)) (cons "kind" (il-get "wire" x))
                            (cons "length_in" (il-get "length_in" (il-path-length (il-lw-vertices ename) nil))))
                      wires))
  )
  (foreach ename (il-entities "CONTROL")
    (setq x (il-xget ename))
    (setq controls (cons (list (cons "id" (il-get "id" x)) (cons "handle" (il-handle ename)) (cons "item_code" (il-get "item_code" x))
                               (cons "cabinet" (il-get "cabinet" x)) (cons "room" (il-get "room" x))
                               (cons "universe" (if (il-get "universe" x) (atoi (il-get "universe" x))))
                               (cons "start" (if (and (il-get "start" x) (/= (il-get "start" x) "auto")) (atoi (il-get "start" x)) "auto"))
                               (cons "control_from" (il-get "control_from" x)) (cons "notes" (il-get "notes" x))
                               (cons "line_key" (il-get "line_key" x)))
                         controls))
  )
  (setq drawing (list (cons "file" (getvar "DWGNAME")) (cons "rev" (il-rev))
                      (cons "scale_verified" (il-true-p (il-setting "scale_verified")))
                      (cons "schedule" (il-setting "schedule")) (cons "project" (il-setting "project"))
                      (cons "schedule_version" (il-setting "schedule_version"))))
  (list
    (cons "drawing" drawing)
    (cons "rooms" (reverse rooms))
    (cons "cabinets" (reverse cabinets))
    (cons "runs" (vl-sort (reverse runs) '(lambda (a b) (< (il-str (il-get "id" a)) (il-str (il-get "id" b))))))
    (cons "styles" (il-styles))
    (cons "psus" (reverse psus))
    (cons "wires" (reverse wires))
    (cons "controls" (vl-sort (reverse controls) '(lambda (a b) (< (il-str (il-get "id" a)) (il-str (il-get "id" b))))))
    (cons "zones" (mapcar '(lambda (zone)
                             (list (cons "id" (il-j zone "id")) (cons "name" (il-j zone "name")) (cons "method" (il-j zone "method"))
                                   (cons "control" (il-j zone "control")) (cons "port" (il-j zone "port"))
                                   (cons "runs" (il-items (il-j zone "runs")))))
                          (il-zones)))
    (cons "groups" (vl-sort (reverse groups) '(lambda (a b) (< (il-str (il-get "id" a)) (il-str (il-get "id" b))))))
    (cons "others" (il-items (il-fetch-json "OTHERS")))
    (cons "overrides" (mapcar '(lambda (o) (list (cons "code" (il-j o "code")) (cons "ref" (il-j o "ref")) (cons "note" (il-j o "note")))) (il-overrides)))
    (cons "fixture_types" (il-model-fixture-types))
    (cons "fixtures" (il-model-fixtures))
    (cons "type_conflicts" (il-type-conflicts))
  )
)

(defun il-update-psu-tag (psu) (il-update-psu-tag-in psu (il-model)))

(defun c:ILUPDATE () (il-begin) (il-update-all T) (il-end))

;; New ids for copies and runs without one, rooms by position, tags and PSU loads; fixture types and
;; their fixtures (il-update-fixtures).
(defun il-update-all (verbose / x id room count moved model rooms)
  (il-fix-copies verbose)
  (il-repair-room-ids verbose)
  (il-clear-loose-markers)
  (il-clear-orphan-tags)
  (setq moved (il-recenter-tags))
  (if (and verbose (> moved 0)) (princ (strcat "\n" (itoa moved) " tag labels centred.")))
  (setq *il-tag-index* (il-tag-index) rooms (il-rooms-index) count 0)
  (foreach ename (il-entities "RUN")
    (setq x (il-xget ename) id (il-get "id" x))
    (if (or (null id) (= id ""))
      (il-xupdate ename (list (cons "id" (il-next-id "RUN" (strcat (if (il-get "type" x) (il-get "type" x) "L") "-")))))
    )
    (setq room (il-room-in rooms (il-run-anchor (il-run-from-entity ename))))
    (if (/= (car room) (il-get "room" x))
      (il-xupdate ename (list (cons "room" (car room)) (cons "location" (cadr room))))
    )
    (il-tag-run ename)
    (setq count (1+ count))
  )
  (foreach kind '("CABINET" "CONTROL")
    (foreach ename (il-entities kind)
      (setq room (il-room-in rooms (il-ref-point ename)))
      (if (/= (car room) (il-get "room" (il-xget ename))) (il-xupdate ename (list (cons "room" (car room)))))
    )
  )
  (foreach ename (il-entities "CABINET") (il-tag-cabinet ename))
  (il-update-fixtures verbose)
  (il-prune-links)
  (il-group-stacked-runs verbose)
  (foreach ename (il-entities "WIRE") (il-tag-wire ename))
  (setq model (il-model))
  (foreach psu (il-entities "PSU") (il-update-psu-tag-in psu model))
  (il-update-groups model)
  (setq *il-tag-index* nil)
  (if verbose (princ (strcat "\n" (itoa count) " runs updated.")))
  count
)

(defun il-clear-markers (/ ss)
  (if (setq ss (ssget "_X" '((0 . "INSERT") (2 . "IL-ISSUE"))))
    (command "_.ERASE" ss "")
  )
)

(defun c:ILCHECK (/ model issues counts ename overrides last-hash x group)
  (il-begin)
  (il-assets-ensure)
  (il-update-all nil)
  (setq model (il-put "nested_fixtures" (il-nested-fixtures) (il-model)) overrides (il-get "overrides" model))
  (setq issues (il-check model (il-catalog) (il-today)))
  (setq last-hash (il-setting "receipt_hash"))
  (if (and last-hash (il-catalog) (/= last-hash (il-model-hash model (il-catalog))))
    (setq issues (append issues (list (il-issue "DRAWING_CHANGED_SINCE_IMPORT" "drawing" "info" "The drawing changed since its last import; run ILQUOTE and import it again"))))
  )
  (il-clear-markers)
  (foreach issue issues
    (princ (strcat "\n" (strcase (il-get "severity" issue)) " " (il-get "code" issue) " " (il-str (il-get "ref" issue)) ": " (il-get "text" issue)
                   (if (il-overridden-p issue overrides) " [overridden]" "")))
    (cond
      ((= (il-get "severity" issue) "info"))
      ((setq ename (il-find-id "RUN" (il-get "ref" issue)))
        (setq *il-layout* (cdr (assoc 410 (entget ename))))
        (il-insert "IL-ISSUE" (il-run-anchor (il-run-from-entity ename)) (il-symbol-scale) "E-ANNO-ISSU" (list (cons "CODE" (il-get "code" issue))))
        (setq *il-layout* nil)
      )
      ((or (setq ename (il-find-id "GROUP" (il-get "ref" issue))) (setq ename (il-find-id "FIXTURE" (il-get "ref" issue))))
        (setq *il-layout* (cdr (assoc 410 (entget ename))))
        (il-insert "IL-ISSUE" (cdr (assoc 10 (entget ename))) (il-symbol-scale) "E-ANNO-ISSU" (list (cons "CODE" (il-get "code" issue))))
        (setq *il-layout* nil)
      )
    )
  )
  ;; Red for an open error, yellow for a warning, green when clean (ByLayer once imported).
  (foreach ename (il-entities "RUN")
    (setq x (il-xget ename))
    (setq group (il-group-entity-of (il-get "id" x)))
    (il-color-run ename (cond ((il-worst-severity issues (il-get "id" x) overrides))
                              ((and group (il-worst-severity issues (il-get "id" (il-xget group)) overrides)))
                              ((il-get "line_key" x) "imported")
                              (T "ok")))
  )
  (setq counts (il-issue-counts issues overrides))
  (princ (strcat "\nILCHECK: " (itoa (car counts)) " errors, " (itoa (cadr counts)) " warnings"
                 (if (> (car counts) 0) ". Fix or override (ILOVERRIDE) the errors before ILQUOTE." ".")))
  (il-end)
)

;; --- Groups: ILGROUP, ILSTACK -----------------------------------------------------------------
;; A group is runs quoted as one multi-run group line (one schedule Type, room, style and power plan).
;; Its tag (IL-GROUPTAG) carries the run ids; a run stacked with ILSTACK is one drawn path standing
;; for several identical runs (shelves above each other), each a member of its group.

(defun il-id-list (text) (if (and text (/= (il-trim text) "")) (il-split text ",")))

;; The group as the model sees it, from its tag and XData.
(defun il-group-from-entity (ename / x)
  (setq x (il-xget ename))
  (list
    (cons "ename" ename)
    (cons "id" (il-get "id" x))
    (cons "handle" (il-handle ename))
    (cons "fixture_type" (il-get "type" x))
    (cons "room" (il-get "room" x))
    (cons "location" (il-get "location" x))
    (cons "runs" (il-id-list (il-get "runs" x)))
    (cons "include" (il-get "include" x))
    (cons "allocation" (il-get "allocation" x))
    (cons "override" (il-number (il-get "override" x)))
    (cons "notes" (il-get "notes" x))
    (cons "line_key" (il-get "line_key" x))
    (cons "configured_name" (il-get "configured_name" x))
    (cons "config_hash" (il-get "config_hash" x))
    (cons "part_number" (il-get "part_number" x))
    (cons "layout" (cdr (assoc 410 (entget ename))))
  )
)

;; The GROUP entity that lists RUN-ID, or nil.
(defun il-group-entity-of (run-id / found)
  (foreach ename (il-entities "GROUP")
    (if (and (null found) (member run-id (il-id-list (il-get "runs" (il-xget ename))))) (setq found ename))
  )
  found
)

(defun il-xcopies (x / copies)
  (setq copies (il-number (il-get "copies" x)))
  (if (and copies (> copies 1)) (fix copies) 1)
)

;; Runs in GROUP (a model group), stacked copies included.
(defun il-group-count (group model / total)
  (setq total 0)
  (foreach run (il-get "runs" model)
    (if (member (il-get "id" run) (il-get "runs" group)) (setq total (+ total (il-run-copies run))))
  )
  total
)

(defun il-update-group-tag-in (ename model / group runs)
  (setq group (il-group-from-entity ename))
  (setq runs (strcat (itoa (il-group-count group model)) " runs" (if (il-group-include-p group) "" "  no PSU")))
  ;; The group tag is the group itself: a "none" view blanks it.
  (il-show-tag ename "GROUP" (il-tag-resolve "GROUP" (il-get "tags" (il-xget ename)) (il-get "fixture_type" group) (il-settings))
               (list (cons "id" (il-get "id" group)) (cons "type" (il-get "fixture_type" group)) (cons "runs" runs)
                     (cons "part" (il-get "part_number" group)))
               (list (cons "TAG" (il-get "id" group))
                     (cons "RUNS" (strcat (il-str (il-get "fixture_type" group)) "  " runs))
                     (cons "PART" (il-str (il-get "part_number" group)))))
)

;; A group's room and location follow its first run; every tag shows Type, run count and part number.
(defun il-update-groups (model / x lead)
  (foreach ename (il-entities "GROUP")
    (setq x (il-xget ename))
    (setq lead (car (vl-remove-if-not '(lambda (run) (member (il-get "id" run) (il-id-list (il-get "runs" x)))) (il-get "runs" model))))
    (if (and lead (or (/= (il-str (il-get "room" lead)) (il-str (il-get "room" x)))
                      (/= (il-str (il-get "location" lead)) (il-str (il-get "location" x)))))
      (il-xupdate ename (list (cons "room" (il-get "room" lead)) (cons "location" (il-get "location" lead))))
    )
    (il-update-group-tag-in ename model)
  )
)

;; Where a run's own group tag goes: just under the run tag.
(defun il-group-tag-point (ename / point)
  (setq point (il-run-anchor (il-run-from-entity ename)))
  (list (car point) (- (cadr point) (* 0.9 (il-symbol-scale))) 0.0)
)

;; A new group tag at POINT for the runs ENAMES, with their room and location and FIXTURE-TYPE (the
;; runs take it too). POWER: (("include" . "1"/"0") ("allocation" . "grouped"/"per_run")).
(defun il-make-group (enames point id fixture-type power / lead insert)
  (setq lead (il-xget (car enames)))
  (setq *il-layout* (cdr (assoc 410 (entget (car enames)))))
  (setq insert (il-insert "IL-GROUPTAG" point (il-symbol-scale) "E-ANNO-TAGS" (list (cons "TAG" id))))
  (setq *il-layout* nil)
  (il-xset insert (append (list (cons "kind" "GROUP") (cons "id" id) (cons "type" fixture-type)
                                (cons "runs" (il-join (mapcar '(lambda (e) (il-get "id" (il-xget e))) enames) ","))
                                (cons "room" (il-get "room" lead)) (cons "location" (il-get "location" lead))
                                (cons "self" (il-handle insert)))
                          power))
  (foreach e enames
    (if (/= (il-str (il-get "type" (il-xget e))) fixture-type) (il-xupdate e (list (cons "type" fixture-type))))
  )
  insert
)

;; Stacked runs no group lists (copied on their own, or taken off a group) get a group each.
(defun il-group-stacked-runs (verbose / x id insert)
  (foreach ename (il-entities "RUN")
    (setq x (il-xget ename) id (il-get "id" x))
    (if (and id (> (il-xcopies x) 1) (null (il-group-entity-of id)))
      (progn
        (setq insert (il-make-group (list ename) (il-group-tag-point ename) (il-next-id "GROUP" "G-") (il-str (il-get "type" x))
                                    (list (cons "include" "1") (cons "allocation" "grouped"))))
        (if verbose (princ (strcat "\nStacked run " id " is now group " (il-get "id" (il-xget insert)) ".")))
      )
    )
  )
)

;; Takes RUN-IDS off every group but KEEP (a group entity, or nil): a run is in one group.
(defun il-ungroup-runs (run-ids keep / x listed)
  (foreach ename (il-entities "GROUP")
    (if (not (equal ename keep))
      (progn
        (setq x (il-xget ename) listed (il-id-list (il-get "runs" x)))
        (if (vl-some '(lambda (id) (member id run-ids)) listed)
          (il-xupdate ename (list (cons "runs" (il-join (vl-remove-if '(lambda (id) (member id run-ids)) listed) ","))))
        )
      )
    )
  )
)

;; The run entities the user selects.
(defun il-select-runs (message / ss index ename result)
  (princ message)
  (if (setq ss (ssget '((0 . "LWPOLYLINE"))))
    (progn
      (setq index 0)
      (repeat (sslength ss)
        (setq ename (ssname ss index) index (1+ index))
        (if (= (il-kind ename) "RUN") (setq result (cons ename result)))
      )
    )
  )
  (reverse result)
)

;; Why the runs ENAMES cannot share a group, or nil. Runs with another style are offered the first
;; run's style (a group has one).
(defun il-group-runs-problem (enames / lead style family rooms answer)
  (setq lead (il-xget (car enames)) style (il-get "style" lead))
  (setq family (if style (il-j (il-style-by-id style) "family")))
  (setq rooms (il-unique-sorted (vl-remove-if '(lambda (room) (or (null room) (= room "")))
                                              (mapcar '(lambda (e) (il-get "room" (il-xget e))) enames))))
  (cond
    ((null style) "\nGive the runs a style first (ILSTYLE).")
    ((not (member family *il-group-families*)) (strcat "\n" (il-str family) " runs cannot be grouped."))
    ((> (length rooms) 1) (strcat "\nThe runs are in rooms " (il-join rooms ", ") "; a group is in one room."))
    ((vl-some '(lambda (e) (/= (il-get "style" (il-xget e)) style)) enames)
      (initget "Yes No")
      (setq answer (getkword (strcat "\nThe runs have different styles. Give them all " (il-style-label (il-style-by-id style)) "? [Yes/No] <Yes>: ")))
      (if (= answer "No")
        "\nRuns in a group need one style."
        (progn
          (foreach e enames
            (if (/= (il-get "style" (il-xget e)) style) (il-xupdate e (list (cons "style" style))))
          )
          nil
        )
      )
    )
  )
)

;; The power policy answered at the prompt; DEFAULTS is a group's XData (or nil for a new group).
(defun il-group-power-ask (defaults / include allocation)
  (initget "Yes No")
  (setq include (getkword (strcat "\nInclude the shared power supplies on the quote? [Yes/No] <"
                                  (if (= (il-get "include" defaults) "0") "No" "Yes") ">: ")))
  (setq include (cond ((= include "No") "0") ((= include "Yes") "1") ((= (il-get "include" defaults) "0") "0") (T "1")))
  (initget "Shared Separate")
  (setq allocation (getkword (strcat "\nRuns share a supply output when the load fits, or one output each? [Shared/Separate] <"
                                     (if (= (il-get "allocation" defaults) "per_run") "Separate" "Shared") ">: ")))
  (setq allocation (cond ((= allocation "Separate") "per_run") ((= allocation "Shared") "grouped")
                         ((= (il-get "allocation" defaults) "per_run") "per_run") (T "grouped")))
  (list (cons "include" include) (cons "allocation" allocation))
)

;; The group picked by its tag, by one of its runs or by a run's tag; nil otherwise.
(defun il-pick-group (message / picked ename owner)
  (if (setq picked (entsel message))
    (progn
      (setq ename (car picked))
      (if (and (= (il-kind ename) "TAG") (setq owner (handent (il-str (il-get "owner" (il-xget ename))))))
        (setq ename owner)
      )
      (cond
        ((= (il-kind ename) "GROUP") ename)
        ((= (il-kind ename) "RUN") (il-group-entity-of (il-get "id" (il-xget ename))))
      )
    )
  )
)

;; Run entities ENAMES in natural id order.
(defun il-runs-in-order (enames)
  (vl-sort enames '(lambda (a b) (il-id-less (il-str (il-get "id" (il-xget a))) (il-str (il-get "id" (il-xget b))))))
)

;; Runs of ENAMES, stacked copies included.
(defun il-member-count (enames) (apply '+ (mapcar '(lambda (e) (il-xcopies (il-xget e))) enames)))

;; How ENAMES split into groups of at most *il-max-group-members*: the runs of each group, in order.
(defun il-group-chunks (enames / sizes)
  (setq sizes (il-split-sizes (mapcar '(lambda (e) (il-xcopies (il-xget e))) enames) *il-max-group-members*))
  (if sizes (il-cut enames sizes) (list enames))
)

(defun il-chunk-text (chunks) (il-join (mapcar '(lambda (chunk) (itoa (il-member-count chunk))) chunks) " + "))

;; Split GROUP (an entity over the limit) evenly: it keeps its id, tag, Type and power with the first
;; runs; the rest go into new groups (next free ids, tags under their first run). Returns the group ids.
(defun il-split-group (group / x enames chunks ids power)
  (setq x (il-xget group)
        enames (vl-remove nil (mapcar '(lambda (run-id) (il-find-id "RUN" run-id)) (il-id-list (il-get "runs" x))))
        chunks (il-group-chunks enames)
        power (list (cons "include" (il-get "include" x)) (cons "allocation" (il-get "allocation" x)))
        ids (list (il-get "id" x)))
  (il-xupdate group (list (cons "runs" (il-join (mapcar '(lambda (e) (il-get "id" (il-xget e))) (car chunks)) ","))))
  (foreach chunk (cdr chunks)
    (setq ids (cons (il-get "id" (il-xget (il-make-group chunk (il-group-tag-point (car chunk)) (il-next-id "GROUP" "G-")
                                                           (il-str (il-get "type" x)) power)))
                    ids))
  )
  (reverse ids)
)

;; Groups over *il-max-group-members* runs, copies included.
(defun il-oversize-groups ()
  (vl-remove-if-not
    '(lambda (group)
       (> (il-member-count (vl-remove nil (mapcar '(lambda (run-id) (il-find-id "RUN" run-id)) (il-id-list (il-get "runs" (il-xget group))))))
          *il-max-group-members*))
    (il-entities "GROUP"))
)

(defun c:ILGROUP (/ action enames problem point id fixture-type power ids group x listed members ename chunks made oversize)
  (il-begin)
  (il-assets-ensure)
  (initget "New Add Remove Power Split Delete")
  (setq action (getkword "\nMulti-run group (one schedule line, shared supplies) [New/Add runs/Remove runs/Power/Split/Delete] <New>: "))
  (cond
    ((or (null action) (= action "New"))
      (setq enames (il-select-runs "\nSelect the runs to quote as one group."))
      (if enames (setq enames (il-runs-in-order enames) chunks (il-group-chunks enames)))
      (cond
        ((null enames) (princ "\nNo runs selected."))
        ((setq problem (il-group-runs-problem enames)) (princ problem))
        ((and (cdr chunks)
              (progn
                (initget "Yes No")
                (= "No" (getkword (strcat "\n" (itoa (il-member-count enames)) " runs (copies included) are more than a group holds ("
                                          (itoa *il-max-group-members*) "). Make " (itoa (length chunks)) " groups of "
                                          (il-chunk-text chunks) "? [Yes/No] <Yes>: ")))))
          (princ (strcat "\nNothing changed. A group holds at most " (itoa *il-max-group-members*) " runs.")))
        ((setq point (getpoint (if (cdr chunks) "\nFirst group's tag location (the others go under their first run): " "\nGroup tag location: ")))
          (setq id (il-ask-id "GROUP" "Group tag" "G-"))
          (setq fixture-type (il-ask "Schedule Type" (il-str (il-get "type" (il-xget (car enames))))))
          (setq power (il-group-power-ask nil))
          (setq ids (mapcar '(lambda (e) (il-get "id" (il-xget e))) enames))
          (il-ungroup-runs ids nil)
          (il-make-group (car chunks) point id fixture-type power)
          (setq made (list id))
          (foreach chunk (cdr chunks)
            (setq made (cons (il-get "id" (il-xget (il-make-group chunk (il-group-tag-point (car chunk)) (il-next-id "GROUP" "G-") fixture-type power)))
                             made))
          )
          (il-update-all nil)
          (if (cdr chunks)
            (princ (strcat "\n" (il-join (reverse made) ", ") ": " (itoa (length ids)) " runs in " (itoa (length chunks)) " groups of "
                           (il-chunk-text chunks) ", each one " fixture-type " line"
                           (if (= (il-get "include" power) "0") ", supplies not included." " with shared supplies.")))
            (princ (strcat "\n" id ": " (il-join ids ", ") " quote as one " fixture-type " line"
                           (if (= (il-get "include" power) "0") ", supplies not included." " with shared supplies.")))
          )
        )
      )
    )
    ((= action "Split")
      (setq oversize (il-oversize-groups))
      (cond
        ((null oversize) (princ (strcat "\nNo group has more than " (itoa *il-max-group-members*) " runs; ILGROUP Remove takes runs off a group.")))
        ((progn
           (initget "Yes No")
           (= "No" (getkword (strcat "\nSplit " (il-join (mapcar '(lambda (g) (il-get "id" (il-xget g))) oversize) ", ")
                                     " (over " (itoa *il-max-group-members*) " runs) into even groups? [Yes/No] <Yes>: "))))
          (princ "\nNothing changed."))
        (T
          (foreach group oversize
            (setq made (il-split-group group))
            (princ (strcat "\n" (car made) " split into " (il-join made ", ") "."))
          )
          (il-update-all nil)
        )
      )
    )
    ((setq group (il-pick-group "\nPick the group tag (or one of its runs): "))
      (setq x (il-xget group) listed (il-id-list (il-get "runs" x)))
      (cond
        ((= action "Delete")
          (initget "Yes No")
          (if (/= (getkword (strcat "\nDelete group " (il-get "id" x) "? Its runs become separate lines and stacked runs are unstacked. [Yes/No] <No>: ")) "Yes")
            (princ "\nNothing changed.")
            (progn
              (foreach run-id listed
                (if (setq ename (il-find-id "RUN" run-id)) (il-xupdate ename (list (cons "copies" "1"))))
              )
              (entdel group)
              (il-update-all nil)
              (princ (strcat "\nGroup " (il-get "id" x) " deleted."))
            )
          )
        )
        ((= action "Power")
          (il-xupdate group (il-group-power-ask x))
          (il-update-all nil)
          (princ (strcat "\nGroup " (il-get "id" x) " power updated."))
        )
        ((= action "Add")
          (setq enames (il-select-runs "\nSelect the runs to add."))
          (setq members (vl-remove nil (mapcar '(lambda (run-id) (il-find-id "RUN" run-id)) listed)))
          (if enames (setq enames (il-runs-in-order (vl-remove-if '(lambda (e) (member e members)) enames))))
          (cond
            ((null enames) (princ "\nNo runs selected."))
            ((setq problem (il-group-runs-problem (append members enames))) (princ problem))
            ((and (cdr (setq chunks (il-group-chunks (append members enames))))
                  (progn
                    (initget "Yes No")
                    (= "No" (getkword (strcat "\nThat makes " (itoa (il-member-count (append members enames))) " runs, more than a group holds ("
                                              (itoa *il-max-group-members*) "). Add them and split " (il-get "id" x) " into "
                                              (itoa (length chunks)) " groups of " (il-chunk-text chunks) "? [Yes/No] <Yes>: ")))))
              (princ "\nNothing changed."))
            (T
              (setq ids (mapcar '(lambda (e) (il-get "id" (il-xget e))) enames))
              (il-ungroup-runs ids group)
              (il-xupdate group (list (cons "runs" (il-join (append listed (vl-remove-if '(lambda (run-id) (member run-id listed)) ids)) ","))))
              (foreach e enames
                (if (/= (il-str (il-get "type" (il-xget e))) (il-str (il-get "type" x))) (il-xupdate e (list (cons "type" (il-get "type" x)))))
              )
              (if (cdr chunks)
                (princ (strcat "\n" (il-get "id" x) " split into " (il-join (il-split-group group) ", ") "."))
              )
              (il-update-all nil)
              (princ (strcat "\n" (il-get "id" x) ": " (il-join (il-id-list (il-get "runs" (il-xget group))) ", ") "."))
            )
          )
        )
        ((= action "Remove")
          (setq enames (il-select-runs "\nSelect the runs to take off the group."))
          (setq ids (mapcar '(lambda (e) (il-get "id" (il-xget e))) enames))
          (il-xupdate group (list (cons "runs" (il-join (vl-remove-if '(lambda (run-id) (member run-id ids)) listed) ","))))
          (il-update-all T)
          (princ (strcat "\n" (il-get "id" x) ": " (il-str (il-join (il-id-list (il-get "runs" (il-xget group))) ", "))
                         ". A stacked run taken off a group gets a group of its own."))
        )
      )
    )
    (T (princ "\nThat is not an ilLumenate group or a run in one."))
  )
  (il-end)
)

(defun c:ILSTACK (/ picked ename x id copies answer label group)
  (il-begin)
  (il-assets-ensure)
  (if (and (setq picked (entsel "\nPick the run that stands for stacked runs (shelves above each other): "))
           (= (il-kind (setq ename (car picked))) "RUN"))
    (progn
      (setq x (il-xget ename) id (il-get "id" x) copies (il-xcopies x))
      (initget 6)
      (setq answer (getint (strcat "\nIdentical runs on " id ", 1 to " (itoa *il-max-group-members*) " (1 unstacks) <" (itoa (max copies 2)) ">: ")))
      (if (null answer) (setq answer (max copies 2)))
      (if (> answer *il-max-group-members*)
        (princ (strcat "\nA group holds at most " (itoa *il-max-group-members*) " runs."))
        (progn
          (setq label (if (> answer 1) (il-trim (il-ask "Label each run as (Shelf gives Shelf 1, Shelf 2...; Enter for the run id)" (il-str (il-get "label" x)))) ""))
          (il-xupdate ename (list (cons "copies" (itoa answer)) (cons "label" label)))
          (setq group (il-group-entity-of id))
          (if (and (> answer 1) (null group))
            (setq group (il-make-group (list ename) (il-group-tag-point ename) (il-next-id "GROUP" "G-") (il-str (il-get "type" x))
                                       (il-group-power-ask nil)))
          )
          (il-update-all nil)
          (princ (strcat "\n" id
                         (if (> answer 1)
                           (strcat " is " (itoa answer) " stacked runs in group " (il-get "id" (il-xget group)) " (one schedule line).")
                           " is one run again.")))
          (if (and (= answer 1) group)
            (princ (strcat " It stays in group " (il-get "id" (il-xget group)) "; ILGROUP Remove takes it off."))
          )
        )
      )
    )
    (princ "\nThat is not an ilLumenate run.")
  )
  (il-end)
)

;; --- ILQUOTE and ILRECEIPT ----------------------------------------------------------------------

(defun c:ILQUOTE (/ catalog model issues counts package hash path rev)
  (il-begin)
  (setq catalog (il-require-catalog))
  (il-update-all nil)
  (setq rev (1+ (il-rev)))
  (setq model (il-model) issues (il-check model catalog (il-today)) counts (il-issue-counts issues (il-get "overrides" model)))
  (setq hash (il-model-hash model catalog))
  (setq model (il-put "drawing" (il-put "rev" rev (il-put "hash" (strcat "sha256:" hash) (il-get "drawing" model))) model))
  (setq package (il-package model catalog issues (il-platform)))
  (setq path (getfiled "Save the drawing package" (strcat (getvar "DWGPREFIX") (vl-filename-base (getvar "DWGNAME")) ".ilq") "json" 1))
  (cond
    ((null path) (princ "\nNo package written."))
    ((not (il-json-write-file package path)) (princ (strcat "\nCould not write " path ". Is it open in another program, or the folder read-only?")))
    (T
      (il-set-setting "rev" rev)
      (il-set-setting "last_package_hash" hash)
      (princ (strcat "\nWrote " path " (revision " (itoa rev) "): " (itoa (length (il-get "runs" model))) " runs, "
                     (if (il-get "groups" model) (strcat (itoa (length (il-get "groups" model))) " groups, ") "")
                     (if (il-get "fixtures" model)
                       (strcat (itoa (length (il-get "fixtures" model))) " fixtures of "
                               (itoa (length (vl-remove-if '(lambda (defn) (= 0 (il-type-count model (il-j defn "code")))) (il-get "fixture_types" model))))
                               " fixture types, ")
                       "")
                     (itoa (length (il-get "rooms" model))) " rooms, " (itoa (length (il-get "psus" model))) " PSUs, "
                     (itoa (length (il-get "wires" model))) " wires; " (itoa (car counts)) " errors, " (itoa (cadr counts)) " warnings."))
      (if (> (car counts) 0) (princ "\nThe portal refuses packages with errors: run ILCHECK, then fix or override them."))
      (princ "\nUpload it on the schedule page: Import Drawing. No prices are in the package.")
    )
  )
  (il-end)
)

;; --- ILTAGS: what each plan tag shows (docs/CAD_TAG_VIEWS_PLAN.md) -----------------------------------

(setq *il-tag-kind-names* '(("Runs" . "RUN") ("Groups" . "GROUP") ("Cabinets" . "CABINET") ("Wires" . "WIRE") ("PSUs" . "PSU")))

(defun il-tag-kind-name (kind) (car (vl-some '(lambda (pair) (if (= (cdr pair) kind) pair)) *il-tag-kind-names*)))

;; A tag setting object of the drawing ("tag_views" kind defaults, "tag_types" Type rules).
(defun il-tag-setting (key / value)
  (setq value (il-setting key))
  (if (il-obj-p value) value (il-obj nil))
)

;; The object a picked entity stands for: a run, group, cabinet outline, wire or PSU itself, or a tag's owner.
(defun il-tag-subject (ename / x kind)
  (setq x (il-xget ename) kind (il-get "kind" x))
  (cond
    ((null ename) nil)
    ((member kind '("RUN" "GROUP" "CABINET" "WIRE" "PSU")) ename)
    ((and (= kind "TAG") (setq ename (il-live (il-get "owner" x))) (member (il-kind ename) '("RUN" "CABINET" "WIRE"))) ename)
  )
)

;; The owners in selection SS, each once.
(defun il-tag-owners (ss / index owner result)
  (if ss
    (progn
      (setq index 0)
      (repeat (sslength ss)
        (setq owner (il-tag-subject (ssname ss index)) index (1+ index))
        (if (and owner (not (member owner result))) (setq result (cons owner result)))
      )
    )
  )
  (reverse result)
)

;; The schedule Types of the drawing's runs and groups, sorted.
(defun il-drawing-types (/ codes code)
  (foreach kind '("RUN" "GROUP")
    (foreach ename (il-entities kind)
      (setq code (il-get "type" (il-xget ename)))
      (if (and code (/= code "") (not (member code codes))) (setq codes (cons code codes)))
    )
  )
  (il-unique-sorted codes)
)

;; Redraw the tags of ENAMES (runs, groups, cabinets, wires, PSUs) with their views.
(defun il-redraw-tags (enames / model)
  (foreach ename enames
    (cond
      ((= (il-kind ename) "RUN") (il-tag-run ename))
      ((= (il-kind ename) "CABINET") (il-tag-cabinet ename))
      ((= (il-kind ename) "WIRE") (il-tag-wire ename))
      ((= (il-kind ename) "GROUP") (il-update-group-tag-in ename (if model model (setq model (il-model)))))
      ((= (il-kind ename) "PSU") (il-update-psu-tag-in ename (if model model (setq model (il-model)))))
    )
  )
  (length enames)
)

;; Ask what tags of KINDS show: the presets they offer ("Full" kept as "full", "Standard" as "standard", so
;; each kind reads them its own way), "Custom" (fields one at a time) and EXTRAS. Returns (label . view), with
;; a nil view for an extra; nil when cancelled.
(defun il-ask-tag-view (kinds title extras / pairs choice known fields field names done)
  (foreach kind kinds
    (foreach preset (il-tag-presets kind)
      (if (not (assoc (car preset) pairs))
        (setq pairs (append pairs (list (cons (car preset) (cond ((= (car preset) "Full") "full")
                                                                ((= (car preset) "Standard") "standard")
                                                                (T (cdr preset)))))))
      )
    )
    (foreach field (il-tag-known kind) (if (not (member field known)) (setq known (append known (list field)))))
  )
  (setq choice (il-choose title (append (mapcar 'car pairs) '("Custom") extras) 1))
  (cond
    ((null choice) nil)
    ((member choice extras) (cons choice nil))
    ((= choice "Custom")
      (while (and (not done) (setq names (vl-remove-if '(lambda (f) (member f fields)) known)))
        (setq field (il-choose (strcat "Add a field (" (if fields (il-join (reverse fields) ", ") "none yet") ")")
                               (append (mapcar '(lambda (f) (cdr (assoc f *il-tag-field-labels*))) names) '("Done"))
                               (if fields (1+ (length names)) 1)))
        (if (or (null field) (= field "Done"))
          (setq done T)
          (setq fields (cons (car (vl-some '(lambda (pair) (if (= (cdr pair) field) pair)) *il-tag-field-labels*)) fields))
        )
      )
      (cons "Custom" (if fields (il-join (reverse fields) ",") "standard"))
    )
    (T (assoc choice pairs))
  )
)

;; An object without KEY.
(defun il-obj-without (obj key)
  (il-obj (vl-remove-if '(lambda (pair) (= (car pair) key)) (cdr obj)))
)

(defun il-list-tag-views (/ views rules count)
  (setq views (il-tag-setting "tag_views") rules (il-tag-setting "tag_types") count 0)
  (princ "\nTags on the plan:")
  (foreach pair *il-tag-kind-names*
    (princ (strcat "\n  " (car pair) ": " (il-tag-label (cdr pair) (il-j views (cdr pair)))))
  )
  (foreach rule (cdr rules)
    (princ (strcat "\n  Type " (car rule) ": " (il-tag-label "RUN" (cdr rule))))
  )
  (foreach pair *il-tag-kind-names*
    (foreach ename (il-entities (cdr pair))
      (if (/= (il-str (il-get "tags" (il-xget ename))) "") (setq count (1+ count)))
    )
  )
  (princ (strcat "\n  " (itoa count) " objects with their own view (ILTAGS Clear puts them back)."))
)

;; Choose what plan tags show: a default per kind, a rule per schedule Type (runs and groups), or a
;; view for picked objects; Clear puts picked objects back on their Type rule or the default.
(defun c:ILTAGS (/ action kind choice codes typed types rules owners raw count)
  (il-begin)
  (initget "Defaults Types Select Clear List")
  (setq action (getkword "\nTags on the plan [Defaults/Types/Select/Clear/List] <List>: "))
  (cond
    ((= action "Defaults")
      (if (and (setq kind (il-choose "Tags of" (mapcar 'car *il-tag-kind-names*) 1))
               (setq kind (cdr (assoc kind *il-tag-kind-names*)))
               (setq choice (il-ask-tag-view (list kind) (strcat (il-tag-kind-name kind) " show") nil)))
        (progn
          (il-set-setting "tag_views" (il-jset (il-tag-setting "tag_views") kind (cdr choice)))
          (setq count (il-redraw-tags (il-entities kind)))
          (princ (strcat "\n" (il-tag-kind-name kind) " show: " (il-tag-label kind (cdr choice)) " (" (itoa count) " redrawn)."))
        )
      )
    )
    ((= action "Types")
      (setq codes (il-drawing-types))
      (if (null codes)
        (princ "\nNo runs or groups have a schedule Type yet.")
        (progn
          (princ (strcat "\nTypes in this drawing: " (il-join codes ", ")))
          (setq typed (il-trim (getstring T "\nTypes (comma separated): ")))
          (setq types (vl-remove-if-not '(lambda (code) (member (strcase code) (mapcar 'strcase (il-split typed ","))))
                                        codes))
          (if (null types) (princ "\nNone of those Types are in this drawing."))
          (if (and types (setq choice (il-ask-tag-view '("RUN" "GROUP") (strcat "Tags of Type " (il-join types ", ") " show") '("Drawing default"))))
            (progn
              (setq rules (il-tag-setting "tag_types"))
              (foreach code types
                (setq rules (if (cdr choice) (il-jset rules code (cdr choice)) (il-obj-without rules code)))
              )
              (il-set-setting "tag_types" rules)
              (setq count (il-redraw-tags (append (il-entities "RUN") (il-entities "GROUP"))))
              (princ (strcat "\nType " (il-join types ", ") ": " (if (cdr choice) (il-tag-label "RUN" (cdr choice)) "drawing default")
                             " (" (itoa count) " runs and groups redrawn)."))
            )
          )
        )
      )
    )
    ((member action '("Select" "Clear"))
      (princ "\nSelect runs, groups, cabinets, wires or PSUs (picking a tag picks what it labels).")
      (setq owners (il-tag-owners (ssget)))
      (cond
        ((null owners) (princ "\nNothing with a tag was selected."))
        ((= action "Clear") (setq raw ""))
        ((setq choice (il-ask-tag-view (il-unique (mapcar 'il-kind owners)) "The selected tags show" nil))
          (setq raw (cdr choice)))
      )
      (if raw
        (progn
          (foreach ename owners (il-xupdate ename (list (cons "tags" raw))))
          (il-redraw-tags owners)
          (princ (strcat "\n" (itoa (length owners)) (if (= raw "") " tags back on their Type rule or the default." " tags updated.")))
        )
      )
    )
    (T (il-list-tag-views))
  )
  (il-end)
)

;; ITEMS without repeats, in order.
(defun il-unique (items / result)
  (foreach item items (if (not (member item result)) (setq result (cons item result))))
  (reverse result)
)

;; Write the drawing's run styles to a style file: upload it on the portal's Resources page to keep
;; them as presets (in every CAD catalog after that) without importing a drawing.
(defun c:ILSTYLEOUT (/ styles custom path)
  (il-begin)
  (setq styles (il-styles) custom (vl-remove-if-not 'il-custom-p styles))
  (cond
    ((null styles) (princ "\nThis drawing has no run styles yet (ILSTYLE)."))
    ((= (length custom) (length styles))
      (princ "\nOnly custom styles here: they have no template to save as a preset. Build them from a template with ILSTYLE."))
    ((null (setq path (getfiled "Save the drawing's styles" (strcat (getvar "DWGPREFIX") (vl-filename-base (getvar "DWGNAME")) "-styles") "json" 1))))
    ((not (il-json-write-file (il-styles-export styles (getvar "DWGNAME")) path))
      (princ (strcat "\nCould not write " path ". Is it open in another program, or the folder read-only?")))
    (T
      (princ (strcat "\n" (itoa (- (length styles) (length custom))) " styles written to " path
                     (if custom (strcat " (" (itoa (length custom)) " custom styles left out)") "")
                     ". Upload the file on the portal Resources page to save them as presets."))
    )
  )
  (il-end)
)

(defun c:ILRECEIPT (/ path receipt index count ename run groups group stamped types defn style marked)
  (il-begin)
  (setq path (getfiled "Import receipt from the portal" (getvar "DWGPREFIX") "json" 0))
  (cond
    ((null path))
    ((null (setq receipt (il-json-read-file path))) (princ (strcat "\nCould not read the receipt: " (il-str *il-jr-error*))))
    ((/= (il-j receipt "schema") "ilq-receipt/1") (princ "\nThis is not an ilLumenate import receipt."))
    (T
      (setq index (il-receipt-index receipt) count 0)
      (foreach ename (il-entities "RUN")
        (setq run (il-run-with-receipt (il-run-from-entity ename) index))
        (if (il-get "line_key" run)
          (progn
            (il-xupdate ename (mapcar '(lambda (key) (cons key (il-str (il-get key run))))
                                      '("line_key" "configured_name" "config_hash" "part_number" "server_in")))
            (il-color-run ename "imported")
            (il-tag-run ename)
            (setq count (1+ count))
          )
        )
      )
      ;; Styles the import saved as presets: the drawing's style now names its preset.
      (setq marked 0)
      (foreach pair (il-receipt-styles receipt)
        (if (and (setq ename (il-find-id "RUN" (car pair)))
                 (setq style (il-style-by-id (il-get "style" (il-xget ename))))
                 (/= (il-j style "preset_name") (il-j (cdr pair) "preset")))
          (progn (il-save-style (il-style-with-preset style (cdr pair))) (setq marked (1+ marked)))
        )
      )
      (setq groups (il-receipt-groups receipt) stamped 0)
      (foreach ename (il-entities "GROUP")
        (setq group (il-group-with-receipt (il-group-from-entity ename) groups))
        (if (il-get "line_key" group)
          (progn
            (il-xupdate ename (mapcar '(lambda (key) (cons key (il-str (il-get key group))))
                                      '("line_key" "configured_name" "config_hash" "part_number")))
            (setq stamped (1+ stamped))
          )
        )
      )
      (if (> stamped 0) (il-update-groups (il-model)))
      (foreach pair (il-receipt-controls receipt)
        (if (and (cdr pair) (setq ename (il-find-id "CONTROL" (car pair))))
          (il-xupdate ename (list (cons "line_key" (cdr pair))))
        )
      )
      ;; Fixture types: the schedule line each became, and how many fixtures were imported.
      (il-update-fixtures nil)
      (setq types 0)
      (foreach pair (il-receipt-types receipt)
        (if (setq defn (il-type-def (car pair)))
          (progn
            (il-type-save (il-type-with-receipt defn (cdr pair) (length (il-type-instances (car pair)))))
            (setq types (1+ types))
          )
        )
      )
      (il-set-setting "schedule" (il-j receipt "schedule"))
      (il-set-setting "schedule_version" (il-j receipt "schedule_version"))
      (il-set-setting "receipt_hash" (substr (il-str (il-jp receipt '("drawing" "hash"))) 8))
      (il-store-json "RECEIPT" receipt)
      (princ (strcat "\n" (itoa count) " runs" (if (> stamped 0) (strcat ", " (itoa stamped) " groups") "")
                     (if (> types 0) (strcat ", " (itoa types) " fixture types") "")
                     " stamped with their schedule lines (" (il-str (il-j receipt "import")) ")."))
      (if (> marked 0)
        (princ (strcat "\n" (itoa marked) " styles saved as presets; download the CAD catalog again to use them in other drawings."))
      )
    )
  )
  (il-end)
)

;; --- Controls in v1: ILCTRL, ILZONE, ILDMX (PRD question 7) ------------------------------------------

(defun il-zones () (il-items (il-fetch-json "ZONES")))

(defun il-control-label (item)
  (strcat (il-str (il-j item "code")) "  " (il-str (il-j item "model")) "  [" (il-str (il-j item "category")) "]")
)

(defun c:ILCTRL (/ catalog point items names choice item id cabinet universe start source picked insert)
  (il-begin)
  (setq catalog (il-require-catalog))
  (il-assets-ensure)
  (setq items (il-items (il-j catalog "controllers")))
  (if (null items)
    (princ "\nThe catalog has no controls. Add controller specs in ERPNext, then download the catalog again.")
    (if (and (setq point (getpoint "\nControl location: "))
             (setq choice (il-choose "Control" (setq names (mapcar 'il-control-label items)) 1)))
      (progn
        (setq item (nth (vl-position choice names) items))
        (setq id (il-ask-id "CONTROL" "Control tag" (if (= (il-j item "kind") "decoder") "DEC-" "CTL-")))
        (setq cabinet (il-cabinet-for point))
        (if (il-true-p (il-j item "receives_dmx"))
          (progn
            (initget 6)
            (setq universe (getint "\nDMX universe <1>: "))
            (initget 6)
            (setq start (getint "\nDMX start address (Enter for auto): "))
            (if (and start (> start 512)) (progn (princ "\nAddresses are 1 to 512; using auto.") (setq start nil)))
          )
        )
        (initget "None")
        (setq picked (entsel "\nPick the control that sends its signal, or [None] <None>: "))
        (if (and (listp picked) picked (= (il-kind (car picked)) "CONTROL")) (setq source (il-get "id" (il-xget (car picked)))))
        (setq insert (il-insert (if (= (il-j item "kind") "decoder") "IL-DECODER" "IL-CONTROLLER") point
                                (* 0.4 (il-symbol-scale)) "E-LITE-CTRL-EQPM"
                                (list (cons "TAG" id) (cons "MODEL" (il-j item "code"))
                                      (cons "DMX_ADDR" (if (il-true-p (il-j item "receives_dmx")) (strcat "U" (itoa (if universe universe 1)) "/" (if start (itoa start) "auto")) "")))))
        (il-xset insert (list (cons "kind" "CONTROL") (cons "id" id) (cons "item_code" (il-j item "code"))
                              (cons "cabinet" (if cabinet (il-get "id" (il-xget cabinet)))) (cons "room" (il-room-at point))
                              (cons "universe" (if (il-true-p (il-j item "receives_dmx")) (itoa (if universe universe 1))))
                              (cons "start" (if start (itoa start) "auto")) (cons "control_from" source) (cons "self" (il-handle insert))))
        (princ (strcat "\n" id ": " (il-str (il-j item "code")) (if cabinet (strcat " in " (il-get "id" (il-xget cabinet))) "")
                       ". Group runs it dims with ILZONE; draw its data cable with ILWIRE (Data)."))
      )
    )
  )
  (il-end)
)

(defun c:ILZONE (/ catalog zones name method picked control item ports port ss index ename runs id kept existing action)
  (il-begin)
  (setq catalog (il-require-catalog))
  (setq zones (il-zones))
  (if zones (princ (strcat "\nZones: " (il-join (mapcar '(lambda (z) (strcat (il-str (il-j z "id")) " " (il-str (il-j z "name")))) zones) ", "))))
  (setq name (il-trim (il-ask "Zone name" "Zone")))
  (setq existing (car (vl-remove-if-not '(lambda (z) (= (strcase (il-str (il-j z "name"))) (strcase name))) zones)))
  (if existing
    (progn
      (initget "Add Replace Delete")
      (setq action (getkword (strcat "\n" (il-j existing "id") " " name " has " (itoa (length (il-items (il-j existing "runs"))))
                                     " runs. [Add runs/Replace its runs/Delete the zone] <Add>: ")))
      (if (null action) (setq action "Add"))
    )
  )
  (cond
    ((= action "Delete")
      (il-store-json "ZONES" (il-arr (vl-remove existing zones)))
      (princ (strcat "\n" (il-j existing "id") " " name " deleted.")))
    (T
      (if existing
        (setq method (il-j existing "method") control (il-j existing "control") port (il-j existing "port"))
        (progn
          (setq method (il-choose "How the zone is dimmed" *il-zone-methods* 1))
          (initget "None")
          (setq picked (entsel "\nPick the control whose output dims it, or [None] <None>: "))
          (if (and (listp picked) picked (= (il-kind (car picked)) "CONTROL"))
            (progn
              (setq control (il-get "id" (il-xget (car picked))))
              (setq item (il-cat-control catalog (il-get "item_code" (il-xget (car picked)))))
              (setq ports (if item (il-control-outputs item)))
              (setq port (if ports (il-choose "Output" ports 1) (il-ask "Output port name" "")))
            )
          )
        )
      )
      (princ "\nSelect the runs in the zone.")
      (if (setq ss (ssget '((0 . "LWPOLYLINE"))))
        (progn
          (setq index 0)
          (repeat (sslength ss)
            (setq ename (ssname ss index) index (1+ index))
            (if (and (= (il-kind ename) "RUN") (il-get "id" (il-xget ename))) (setq runs (cons (il-get "id" (il-xget ename)) runs)))
          )
        )
      )
      (setq runs (reverse runs))
      (if (and (= action "Add") existing)
        (foreach id (il-items (il-j existing "runs")) (if (not (member id runs)) (setq runs (cons id runs))))
      )
      (if (null runs)
        (princ "\nNo runs selected; the zone was not saved.")
        (progn
          (setq id (if existing (il-j existing "id") (il-next-zone-id zones)))
          ;; A run belongs to one zone: take the selected runs out of the others.
          (foreach zone zones
            (if (/= (il-j zone "id") id)
              (setq kept (cons (il-jset zone "runs" (il-arr (vl-remove-if '(lambda (run) (member run runs)) (il-items (il-j zone "runs"))))) kept))
            )
          )
          (setq zones (append (reverse kept)
                              (list (il-obj (list (cons "id" id) (cons "name" name) (cons "method" method)
                                                  (cons "control" control) (cons "port" port) (cons "runs" (il-arr runs)))))))
          (il-store-json "ZONES" (il-arr zones))
          (princ (strcat "\n" id " " name ": " (itoa (length runs)) " runs, " (il-str method) (if control (strcat " from " control "/" (il-str port)) "") "."))
        )
      )
    )
  )
  (il-end)
)

(defun c:ILDMX (/ catalog patch point rows scale)
  (il-begin)
  (setq catalog (il-require-catalog))
  (il-assets-ensure)
  (setq patch (il-dmx-patch (il-model) catalog))
  (if (null patch)
    (princ "\nNo DMX receivers in the drawing.")
    (progn
      (princ "\nDMX patch (preview; the System Designer exports the final patch):")
      (foreach row patch
        (princ (strcat "\n  U" (itoa (car row)) "  " (il-str (nth 1 row)) "  " (itoa (nth 2 row)) "-" (itoa (nth 3 row)) (if (nth 4 row) "  (auto)" "")))
      )
      (if (setq point (getpoint "\nTop-left corner for the patch table (Enter to skip): "))
        (progn
          (setq scale (if (il-paper-space-p) 1.0 (il-symbol-scale)))
          (setq rows (cons '("UNIVERSE" "CONTROL" "START" "END" "") (mapcar '(lambda (row) (list (itoa (car row)) (il-str (nth 1 row)) (itoa (nth 2 row)) (itoa (nth 3 row)) (if (nth 4 row) "auto" ""))) patch)))
          (il-table point rows (mapcar '(lambda (w) (* w scale)) '(0.9 1.0 0.6 0.6 0.5)) (* 0.09375 scale))
        )
      )
    )
  )
  (il-end)
)

;; --- Outputs: ILOUT, ILRISER, ILSTRIP (plan 4.1, 4.2, 4.5) ----------------------------------------

;; A text table at POINT: ROWS are lists of strings, the first row the header.
(defun il-table (point rows widths height / y x row-height)
  (setq y (cadr point) row-height (* 2.0 height))
  (foreach row rows
    (setq x (car point))
    (mapcar '(lambda (cell width)
               (entmake (list '(0 . "TEXT") '(8 . "E-ANNO-SCHD") (list 10 (+ x (* 0.25 height)) (- y (* 1.5 height)) 0.0) (cons 40 height) (cons 1 (il-str cell))))
               (setq x (+ x width)))
            row widths)
    (entmake (list '(0 . "LINE") '(8 . "E-ANNO-SCHD") (list 10 (car point) (- y row-height) 0.0) (list 11 x (- y row-height) 0.0)))
    (setq y (- y row-height))
  )
  y
)

(defun c:ILOUT (/ point receipt rows scale cuts members supplies widths at types sheets)
  (il-begin)
  (il-assets-ensure)
  (il-update-fixtures nil)
  (setq receipt (il-fetch-json "RECEIPT") types (il-fixture-types))
  (cond
    ((and (null receipt) (null types))
      (princ "\nRun ILRECEIPT first: the run schedule and cut list show the server's numbers, not the drawing's."))
    ((setq point (getpoint (if receipt "\nTop-left corner of the run schedule: " "\nTop-left corner of the fixture type schedule: ")))
      (setq scale (if (il-paper-space-p) 1.0 (il-symbol-scale)) at point)
      (if receipt
        (progn
          (setq rows (list '("RUN" "TYPE" "PART NUMBER" "DRAWN IN" "BUILT IN" "CUT LIST (IN)")))
          (foreach run (il-items (il-j receipt "runs"))
            (setq cuts (il-join (mapcar '(lambda (x) (il-num-text x 2)) (il-items (il-j run "cut_list_in"))) " + "))
            (setq rows (append rows (list (list (il-str (il-j run "id")) (il-str (il-j run "fixture_type")) (il-str (il-j run "part_number"))
                                                (il-num-text (il-j run "drawn_length_in") 2)
                                                (il-num-text (il-j run "server_length_in") 2) cuts))))
          )
          ;; Each group is one schedule line: its runs (stacked copies each), then its shared supplies.
          (foreach group (il-items (il-j receipt "groups"))
            (setq members (il-join (mapcar '(lambda (m) (strcat (il-str (il-j m "label")) " " (il-num-text (il-j m "server_length_in") 2)))
                                           (il-items (il-j group "members")))
                                   ", "))
            (setq supplies (il-join (mapcar '(lambda (s) (strcat (il-str (il-j s "qty")) " x " (il-str (il-j s "item_code"))))
                                            (il-items (il-j group "supplies")))
                                    ", "))
            (setq rows (append rows (list (list (il-str (il-j group "id")) (il-str (il-j group "fixture_type")) (il-str (il-j group "part_number"))
                                                "" (il-num-text (il-j group "server_length_in") 2) members))))
            (if (/= supplies "")
              (setq rows (append rows (list (list "" "" "Shared supplies" "" "" supplies))))
            )
          )
          (setq widths (mapcar '(lambda (w) (* w scale)) '(0.8 0.6 2.6 0.9 0.9 2.4)))
          (il-table point rows widths (* 0.09375 scale))
          (setq at (list (+ (car point) (il-sum widths) (* 0.5 scale)) (cadr point) 0.0))
          ;; The spec sheets of the templates the drawing's styles use (catalog links), beside it.
          (if (and (il-catalog) (setq sheets (il-spec-sheet-rows (il-catalog) (il-styles))))
            (progn
              (setq widths (mapcar '(lambda (w) (* w scale)) '(1.4 5.0)))
              (il-table at sheets widths (* 0.09375 scale))
              (setq at (list (+ (car at) (il-sum widths) (* 0.5 scale)) (cadr at) 0.0))
            )
          )
          (princ (strcat "\nRun schedule from import " (il-str (il-j receipt "import")) ". Production builds from the BOM, not this table."))
        )
        (princ "\nNo import receipt yet: the fixture type schedule only (ILRECEIPT adds the run schedule).")
      )
      ;; Other makers' fixture types beside it: counted from the drawing, no receipt needed.
      (if types
        (progn
          (il-table at (il-type-schedule-rows (list (cons "fixture_types" types) (cons "fixtures" (il-model-fixtures))))
                    (mapcar '(lambda (w) (* w scale)) '(0.8 1.6 1.8 2.4 0.6)) (* 0.09375 scale))
          (princ (strcat "\nFixture type schedule: " (itoa (length types)) " types, counted in this drawing."))
        )
      )
    )
  )
  (il-end)
)

(defun c:ILRISER (/ path point scale)
  (il-begin)
  (princ "\nThe System Designer exports the riser as DXF. Open it, SAVEAS a DWG, then attach that DWG here.")
  (if (and (setq path (getfiled "Riser drawing (DWG saved from the designer's DXF)" (getvar "DWGPREFIX") "dwg" 0))
           (setq point (getpoint "\nInsertion point: ")))
    (progn
      (setq scale (if (il-paper-space-p) 1.0 (il-symbol-scale)))
      (command "_.-XREF" "_Attach" path "_non" point scale scale 0)
      (princ (strcat "\nRiser attached at " (if (= scale 1.0) "full size." (strcat "the plot scale (" (il-scale-text scale) ")."))))
    )
  )
  (il-end)
)

(defun il-strip-xdata (/ ss index ename)
  (if (setq ss (ssget "_X" (list (list -3 (list *il-app*)))))
    (progn
      (setq index 0)
      (repeat (sslength ss)
        (setq ename (ssname ss index) index (1+ index))
        (entmod (append (vl-remove-if '(lambda (item) (= (car item) -3)) (entget ename)) (list (list -3 (list *il-app*)))))
      )
    )
  )
  (dictremove (namedobjdict) *il-dict*)
)

(defun c:ILSTRIP (/ path)
  (il-begin)
  (setq path (getfiled "Save a copy for the architect as" (strcat (getvar "DWGPREFIX") (vl-filename-base (getvar "DWGNAME")) "-architect") "dwg" 1))
  (cond
    ((null path))
    ((= (strcase path) (strcase (strcat (getvar "DWGPREFIX") (getvar "DWGNAME"))))
      (princ "\nPick a new name: ILSTRIP must not overwrite the drawing you are working in."))
    (T
      (if (findfile path) (command "_.SAVEAS" "" path "_Y") (command "_.SAVEAS" "" path))
      (il-clear-markers)
      (il-strip-xdata)
      (command "_.QSAVE")
      (princ (strcat "\nSaved " path " without ilLumenate data. You are now in the copy; reopen the original to keep working."))
    )
  )
  (il-end)
)

;; --- ILVERSION, ILHELP ------------------------------------------------------------------------

(defun c:ILVERSION ()
  (princ (strcat "\nilLumenate CAD toolkit " *il-version* " on " (il-platform)))
  (foreach pair (il-capabilities) (princ (strcat "\n  " (car pair) ": " (il-str (cdr pair)))))
  (if (il-catalog) (princ (strcat "\n  catalog: " (substr (il-str (il-j (il-catalog) "hash")) 1 8) " generated " (il-str (il-j (il-catalog) "generated_at")))))
  (if (and (il-catalog) (il-toolkit-outdated (il-catalog))) (princ (strcat "\n  " (il-toolkit-outdated (il-catalog)) ".")))
  (princ)
)

(defun c:ILHELP ()
  (foreach line
    '("ilLumenate CAD toolkit: draw, check, upload. The portal builds the products and the quote."
      "  ILSETUP     layers, blocks, schedule name, symbol scale, title block"
      "  ILCATALOG   load the CAD catalog downloaded from the portal; lists the templates changed since the last one"
      "  ILSTYLE     choose a run style: saved preset, tape or neon template, a linear fixture configured like the portal,"
      "              an extrusion kit with its tape (finish, lens, mounting, then a compatible tape), or your own custom"
      "              style (no template)"
      "  ILTAPE      draw runs from the feed end, one after another; ILCONVERT turns lines, arcs and polylines into runs"
      "  ILRESTYLE   change the style of runs already drawn; they keep their id, feed, jumpers and schedule line"
      "  ILEXTR      put selected tape runs in an extrusion kit: kit, finish, lens, mounting once; each run keeps its tape"
      "  ILJUMPER    jumper at a snapped point on a run (again to remove); Span marks a gap between two snapped points"
      "  ILFEED      snap to the feed end; feed direction, lead length (the template's standard leads) and feed method"
      "  ILSCALE     calibrate an underlay; ILROOM rooms"
      "  ILCAB       cabinet outline at real size: two corners, Size (width, depth, centre) or Point (last size);"
      "              Edit changes rating, access note and size, and turns an old cabinet symbol into an outline"
      "  ILPSU       place a PSU (the current style's listed supplies first); inside a cabinet outline it goes in that cabinet"
      "  ILCONNECT   add or remove runs on a PSU; ILWIRE draw a wire path (ends: PSU, control, fixture, run, or in a cabinet)"
      "  ILROUTE     wire many runs, fixtures or controls back to one place: evenly spaced parallel wires on a shared path;"
      "              select its wires to route them again; Settings (spacing, direction, corners), Lengths (wire schedule)"
      "  ILSTACK     one drawn run is several identical runs (shelves above each other): one group line"
      "  ILGROUP     quote runs as one multi-run group line with shared supplies; add, remove, power, split (over 12 runs), delete"
      "  ILCTRL      place a controller or decoder; ILZONE add, change or delete a zone; ILDMX patch"
      "  ILTYPE      another maker's fixture drawn as a symbol and counted: New (from drawn geometry), Place, Edit,"
      "              Symbol, Variant (D1-EM), Library (from the catalog), Adopt (an existing block), List, Delete"
      "  ILAMEND     selected fixtures (or every one of a type): placement details, Variant, Type, Clear"
      "  ILOTHER     add, replace or delete another manufacturer's line that is not drawn (a quantity)"
      "  ILOVERRIDE  accept a check with a reason, or remove an override"
      "  ILUPDATE    ids (renumbers copies), rooms, tags and links; ILCHECK checks and colours runs"
      "  ILQUOTE     write the .ilq.json package; upload it with Import Drawing on the schedule page"
      "  ILTAGS      what plan tags show: a default per kind, a rule per schedule Type, or picked objects"
      "              (Standard, Full, Type only, Type and length, Tag only, None, Custom)"
      "  ILSTYLEOUT  write the drawing's run styles to a file; upload it on the portal Resources page as presets"
      "  ILRECEIPT   stamp line keys and part numbers from the import receipt; styles saved as presets name them"
      "  ILOUT       run schedule and cut list from the receipt, spec sheet links, fixture type schedule; ILRISER riser"
      "  ILSTRIP     save a copy without ilLumenate data; ILVERSION version and capabilities")
    (princ (strcat "\n" line))
  )
  (princ)
)

(princ (strcat "\nilLumenate CAD toolkit " *il-version* " loaded. Type ILHELP."))
(princ)
