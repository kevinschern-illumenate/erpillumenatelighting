;;; il-catalog.lsp -- ilLumenate CAD toolkit: the CAD catalog (cad-catalog/1) and its lookups.
;;;
;;; The catalog is a file the dealer downloads from the portal (no network calls from AutoCAD). It
;;; holds templates, variants, profiles and run styles, never prices. Pure: CI runs it.

(setq *il-catalog* nil *il-catalog-path* nil)

(defun il-catalog-read (path / catalog)
  (setq catalog (il-json-read-file path))
  (cond
    ((null catalog) nil)
    ((/= (il-j catalog "schema") "cad-catalog/1")
      (setq *il-jr-error* "This file is not an ilLumenate CAD catalog (cad-catalog/1)")
      nil
    )
    (T catalog)
  )
)

(defun il-tape-family-p (family)
  (member family '("LED Tape" "COB Tape" "LED Neon"))
)

;; The template FAMILY/CODE offers, as its catalog object, or nil when the catalog does not offer it.
(defun il-cat-template (catalog family code / found section)
  (setq section
    (cond
      ((il-tape-family-p family) "templates")
      ((= family "Linear Fixture") "fixture_templates")
      ((= family "Extrusion Kit") "kit_templates")
    )
  )
  (if section
    (foreach item (il-items (il-j catalog section))
      (if (and (null found) (= (il-j item "code") code)
               (or (/= section "templates") (= (il-j item "family") family)))
        (setq found item)
      )
    )
  )
  found
)

(defun il-cat-profile (catalog code / found)
  (foreach item (il-items (il-j catalog "profiles"))
    (if (and (null found) (= (il-j item "code") code)) (setq found item))
  )
  found
)

(defun il-cat-style (catalog id / found)
  (foreach item (il-items (il-j catalog "styles"))
    (if (and (null found) (= (il-j item "id") id)) (setq found item))
  )
  found
)

(defun il-cat-option (template key / found)
  (foreach option (il-items (il-j template "options"))
    (if (and (null found) (= (il-j option "key") key)) (setq found option))
  )
  found
)

;; The variant matching SELECTIONS (environment, CCT, output); the template default otherwise.
(defun il-cat-variant (template selections / best best-score score default)
  (setq best-score -1)
  (foreach variant (il-items (il-j template "variants"))
    (if (= (il-j variant "id") (il-j template "default_variant")) (setq default variant))
    (setq score 0)
    (foreach key '("environment_rating" "cct" "output_level")
      (cond
        ((null (il-j selections key)))
        ((null (il-j variant key)))
        ((= (il-j selections key) (il-j variant key)) (setq score (1+ score)))
        (T (setq score -100))
      )
    )
    (if (> score best-score) (setq best variant best-score score))
  )
  (if (>= best-score 0) best default)
)

;; The tape style that carries the light: the style itself, or a kit style's tape.
(defun il-style-tape (style)
  (if (= (il-j style "family") "Extrusion Kit") (il-j style "tape") style)
)

;; The variant a style draws with (nil for linear fixtures, whose tape the configurator picks). A
;; custom style's is made from its own numbers (il-custom-variant). Every hint and check asks here.
(defun il-style-variant (catalog style / tape template)
  (cond
    ((il-custom-p style) (il-custom-variant style))
    ((= (il-j style "family") "Linear Fixture") (il-linear-variant catalog style))
    (T
      (setq tape (il-style-tape style))
      (if (and tape (il-tape-family-p (il-j tape "family")))
        (if (setq template (il-cat-template catalog (il-j tape "family") (il-j tape "template")))
          (il-cat-variant template (il-j tape "selections"))
        )
      )
    )
  )
)

;; The tape behind a linear style, as the configurator picks it: its combination's tape for the style's
;; delivered output (w_per_ft, cut_mm, max_run_vd_ft), marked "linear" with the template's endcap and
;; leader allowances for the lit length. nil when the catalog does not carry it.
(defun il-linear-variant (catalog style / template selections combo output found)
  (setq template (il-cat-template catalog "Linear Fixture" (il-j style "template"))
        selections (il-j style "selections"))
  (if (and template (il-j template "linear"))
    (progn
      (setq combo (car (il-linear-combos (il-j template "linear") (il-j selections "led_package_code")
                                         (il-j selections "environment_rating_code") (il-j selections "cct_code")
                                         (il-j selections "lens_appearance_code")))
            output (il-number (il-j selections "delivered_output_value")))
      (foreach tape (il-items (il-j combo "tapes"))
        (if (and (null found) output (equal (float (il-j tape "output")) (float output) 0.001))
          (setq found tape)
        )
      )
      (if found
        (il-jset (il-jset (il-jset found "linear" (il-bool T)) "endcap_in" (il-j template "endcap_allowance_in"))
                 "leader_in" (il-j template "leader_allowance_in"))
      )
    )
  )
)

;; The profile a style draws: a kit's chosen finish's profile (each finish is its own extrusion), else
;; the kit's or the linear template's default profile.
(defun il-style-profile (catalog style / template entry code)
  (if (setq template (il-cat-template catalog (il-j style "family") (il-j style "template")))
    (progn
      (if (= (il-j style "family") "Extrusion Kit")
        (setq entry (il-kit-entry template "finishes" (il-j (il-j style "selections") "finish")))
      )
      (setq code (if (il-j entry "profile") (il-j entry "profile") (il-j template "profile")))
      (if code (il-cat-profile catalog code))
    )
  )
)

;; A short label for a style: its own label, else family and template. Custom styles say so.
(defun il-style-label (style)
  (cond
    ((il-custom-p style) (strcat (il-custom-label style) " (custom)"))
    ((il-j style "label"))
    ((il-j style "preset"))
    (T (strcat (il-j style "template") " " (il-j style "family")))
  )
)

;; What a style is: its family, or for a custom style the family it was defined as.
(defun il-style-family (style)
  (if (il-custom-p style) (il-str (il-j (il-j style "custom") "family")) (il-j style "family"))
)

;; --- Custom styles ------------------------------------------------------------------------------
;; A style the user defines in CAD without a catalog template (ILSTYLE "Custom style"): id
;; "custom:<CODE>", family "Custom", template CODE, no selections, and a "custom" object with code,
;; label, family, color and the optional w_per_ft, voltage_v, cut_in, max_run_ft, part_number, notes
;; (the ilq/2 custom style). Its numbers drive the hints and checks; on import it is mapped to a preset,
;; or becomes a custom schedule line for Sales to price.

(setq *il-custom-families* '("LED Tape" "COB Tape" "LED Neon" "Linear Fixture" "Extrusion Kit" "Other"))

;; Default colours (AutoCAD colour index) by family; they keep off red, yellow and green, which mark
;; ILCHECK states.
(setq *il-custom-colors*
  '(("LED Tape" . 30) ("COB Tape" . 40) ("LED Neon" . 6) ("Linear Fixture" . 4) ("Extrusion Kit" . 5) ("Other" . 7)))

;; The numbers a custom style may carry, as the ilq/2 schema bounds them: (key low high low-allowed).
(setq *il-custom-numbers*
  '(("w_per_ft" 0 1000 T) ("voltage_v" 0 1000 nil) ("cut_in" 0 1000 nil) ("max_run_ft" 0 10000 nil)))

;; Free text a custom style may carry, with its longest length.
(setq *il-custom-texts* '(("part_number" . 140) ("notes" . 1000)))

(defun il-custom-p (style) (= (il-j style "family") "Custom"))

(defun il-custom-label (style / label)
  (setq label (il-j (il-j style "custom") "label"))
  (cond
    ((and label (/= (il-trim label) "")) label)
    ((il-j style "label"))
    (T (il-str (il-j style "template")))
  )
)

(defun il-custom-default-color (family / color)
  (if (setq color (cdr (assoc family *il-custom-colors*))) color 7)
)

(defun il-custom-color-ok (value)
  (and (numberp value) (= value (fix value)) (>= value 1) (<= value 255))
)

;; True when VALUE is a number the schema accepts for KEY (one of *il-custom-numbers*).
(defun il-custom-number-ok (key value / row)
  (setq row (assoc key *il-custom-numbers*))
  (and row (numberp value) (<= value (caddr row))
       (if (cadddr row) (>= value (cadr row)) (> value (cadr row))))
)

;; A custom style code from LABEL: upper-case letters and digits, any other run of characters one "-",
;; at most 24 characters, starting and ending with a letter or digit ("Cove 24V 4.4 W/ft" -> "COVE-24V-4-4-W-FT").
(defun il-custom-slug (label / text index char code out)
  (setq text (strcase (il-trim label)) index 1 out "")
  (while (<= index (strlen text))
    (setq char (substr text index 1) code (ascii char) index (1+ index))
    (cond
      ((or (< 47 code 58) (< 64 code 91)) (setq out (strcat out char)))
      ((and (/= out "") (/= (substr out (strlen out) 1) "-")) (setq out (strcat out "-")))
    )
  )
  (setq out (vl-string-right-trim "-" (substr out 1 24)))
  (if (= out "") "CUSTOM" out)
)

;; The codes STYLES (the drawing's) already use: custom styles' codes and every "custom:<x>" id.
(defun il-custom-codes (styles / codes id)
  (foreach style styles
    (setq id (il-str (il-j style "id")))
    (if (il-starts-with id "custom:") (setq codes (cons (substr id 8) codes)))
    (if (il-custom-p style) (setq codes (cons (il-str (il-j style "template")) codes)))
  )
  codes
)

;; A new style's code: LABEL's slug, made unique among STYLES ("COVE", "COVE-2", ...).
(defun il-custom-new-code (label styles)
  (il-unique-id (il-custom-slug label) (il-custom-codes styles) 24)
)

;; The custom style CODE from ANSWERS (("label" . text) ("family" . f) ("color" . n) ("w_per_ft" . x) ...).
;; A blank label is the code; an unknown family is "Other"; a missing or bad colour is the family's;
;; numbers out of the schema's range and blank texts are left out; texts are cut to the schema's length.
(defun il-custom-style (code answers / family label value pairs)
  (setq family (il-get "family" answers))
  (if (not (member family *il-custom-families*)) (setq family "Other"))
  (setq label (substr (il-trim (il-get "label" answers)) 1 140))
  (if (= label "") (setq label code))
  (setq value (il-get "color" answers))
  (setq pairs (list (cons "code" code) (cons "label" label) (cons "family" family)
                    (cons "color" (if (il-custom-color-ok value) (fix value) (il-custom-default-color family)))))
  (foreach row *il-custom-numbers*
    (setq value (il-get (car row) answers))
    (if (il-custom-number-ok (car row) value) (setq pairs (append pairs (list (cons (car row) value)))))
  )
  (foreach row *il-custom-texts*
    (setq value (il-trim (il-get (car row) answers)))
    (if (/= value "") (setq pairs (append pairs (list (cons (car row) (substr value 1 (cdr row)))))))
  )
  (il-obj (list (cons "id" (strcat "custom:" code)) (cons "label" label) (cons "family" "Custom")
                (cons "template" code) (cons "selections" (il-obj nil)) (cons "custom" (il-obj pairs))))
)

;; The variant a custom style draws with: its W/ft, its cut increment in mm (free cut without one) and
;; its max run as the voltage-drop max run (il-run-split still applies the 85 W per run rule).
(defun il-custom-variant (style / custom cut)
  (setq custom (il-j style "custom") cut (il-j custom "cut_in"))
  (if (not (il-custom-number-ok "cut_in" cut)) (setq cut nil))
  (il-obj
    (list
      (cons "id" (strcat "custom:" (il-str (il-j style "template"))))
      (cons "w_per_ft" (if (il-custom-number-ok "w_per_ft" (il-j custom "w_per_ft")) (il-j custom "w_per_ft")))
      (cons "cut_mm" (if cut (* cut *il-mm-per-in*)))
      (cons "free_cut" (il-bool (null cut)))
      (cons "max_run_vd_ft" (if (il-custom-number-ok "max_run_ft" (il-j custom "max_run_ft")) (il-j custom "max_run_ft")))
      ;; The user's own max run always wins, over the 85 W per run rule too.
      (cons "max_run_override_ft" (if (il-custom-number-ok "max_run_ft" (il-j custom "max_run_ft")) (il-j custom "max_run_ft")))
      (cons "voltage_v" (if (il-custom-number-ok "voltage_v" (il-j custom "voltage_v")) (il-j custom "voltage_v")))
    )
  )
)

;; ILCHECK's note on a custom run (info: it never blocks).
(defun il-custom-issue-text (style)
  (strcat "Uses custom style " (il-custom-label style) " (" (il-str (il-j style "template"))
          "); the import maps it to a preset, or adds a custom line for Sales to price")
)

;; The colour (AutoCAD colour index) of a run of STYLE in STATE ("error", "warning", "imported", "ok"):
;; red and yellow for problems; else a custom style's own colour, green (the tape layer's, dark enough to
;; print), or ByLayer once imported.
(defun il-run-color (state style / color)
  (if (il-custom-p style)
    (setq color (il-j (il-j style "custom") "color")
          color (if (il-custom-color-ok color) (fix color) (il-custom-default-color (il-style-family style))))
  )
  (cond
    ((= state "error") 1)
    ((= state "warning") 2)
    (color color)
    ((= state "imported") 256)
    (T 92)
  )
)

;; Days between two "YYYY-MM-DD..." dates (approximate: 365-day years, 30.4-day months are fine
;; for a 30-day staleness warning).
(defun il-day-number (text)
  (+ (* 365.25 (atoi (substr text 1 4))) (* 30.44 (atoi (substr text 6 2))) (atoi (substr text 9 2)))
)

(defun il-days-between (from to)
  (fix (- (il-day-number to) (il-day-number from)))
)

;; A staleness warning, or nil. TODAY is "YYYY-MM-DD".
(defun il-catalog-stale (catalog today / days limit)
  (setq limit (il-jp catalog '("settings" "stale_days")))
  (if (null limit) (setq limit 30))
  (if (il-j catalog "generated_at")
    (progn
      (setq days (il-days-between (il-j catalog "generated_at") today))
      (if (> days limit)
        (strcat "The CAD catalog is " (itoa days) " days old; download the current one from the portal")
      )
    )
  )
)

;; A warning when the catalog asks for a newer toolkit (settings.min_toolkit_version), or nil.
(defun il-toolkit-outdated (catalog / minimum)
  (setq minimum (il-jp catalog '("settings" "min_toolkit_version")))
  (if (and minimum (/= (il-str minimum) "") (il-version< *il-version* (il-str minimum)))
    (strcat "This CAD toolkit is " *il-version* "; the catalog needs " (il-str minimum)
            " or newer. Download the current toolkit from the portal Resources page")
  )
)

;; --- Linear fixture styles -------------------------------------------------------------------------
;; A linear template's "linear" object is the portal linear configurator's cascade, precomputed by the
;; portal: LED package, environment, CCT and lens narrow the buildable combos; each combo lists the
;; delivered outputs (lm/ft) the lens allows. The portal picks the tape from the output on import.

;; The combos matching the choices made so far (a nil choice matches anything).
(defun il-linear-combos (linear package environment cct lens / result)
  (foreach combo (il-items (il-j linear "combos"))
    (if (and (or (null package) (= (il-j combo "led_package") package))
             (or (null environment) (= (il-j combo "environment") environment))
             (or (null cct) (= (il-j combo "cct") cct))
             (or (null lens) (= (il-j combo "lens") lens)))
      (setq result (cons combo result))
    )
  )
  (reverse result)
)

;; The entries of LIST-KEY ("led_packages", "environments", "ccts", "lenses") some combo still
;; matching the earlier choices uses at COMBO-KEY, in catalog order.
(defun il-linear-choices (linear list-key combo-key package environment cct / combos)
  (setq combos (il-linear-combos linear package environment cct nil))
  (vl-remove-if-not
    '(lambda (entry) (vl-some '(lambda (combo) (= (il-j combo combo-key) (il-j entry "value"))) combos))
    (il-items (il-j linear list-key))
  )
)

;; The delivered outputs (lm/ft) of one full combination, as {value, label} entries.
(defun il-linear-outputs (linear package environment cct lens)
  (mapcar '(lambda (value) (il-obj (list (cons "value" value) (cons "label" (strcat (il-num->str value 0) " lm/ft")))))
          (il-items (il-j (car (il-linear-combos linear package environment cct lens)) "outputs")))
)

;; A lens entry labelled with its light transmission, as the portal shows it.
(defun il-linear-lens-entry (entry)
  (il-jset entry "label"
    (strcat (il-str (il-j entry "label"))
            (if (il-j entry "transmission_pct") (strcat " (" (il-num->str (il-j entry "transmission_pct") 1) "% transmission)") "")))
)

;; The run style a set of linear CHOICES makes: (("package" . v) ("environment" . v) ("cct" . v)
;; ("lens" . v) ("output" . lm/ft) ("mounting" . v) ("finish" . v) ("feed_type" . v)
;; ("feed_direction" . v)). Selections use the portal configurator's own keys, so the import builds it
;; exactly as a fixture configured in the portal; the feed defaults go on the style's segments.
(defun il-linear-style (template choices label / selections feed)
  (setq selections (list (cons "fixture_template_code" (il-j template "code"))))
  (foreach pair '(("package" . "led_package_code") ("environment" . "environment_rating_code") ("cct" . "cct_code")
                  ("lens" . "lens_appearance_code") ("mounting" . "mounting_method_code") ("finish" . "finish_code"))
    (if (il-get (car pair) choices) (setq selections (append selections (list (cons (cdr pair) (il-get (car pair) choices))))))
  )
  (if (il-get "output" choices) (setq selections (append selections (list (cons "delivered_output_value" (il-get "output" choices))))))
  (foreach pair '(("feed_type" . "start_power_feed_type") ("feed_direction" . "start_feed_direction")
                  ("feed_type" . "end_power_feed_type") ("feed_direction" . "end_feed_direction"))
    (if (il-get (car pair) choices) (setq feed (append feed (list (cons (cdr pair) (il-get (car pair) choices))))))
  )
  (il-obj (append (list (cons "id" (strcat "custom:" label)) (cons "label" label) (cons "family" "Linear Fixture")
                        (cons "template" (il-j template "code")) (cons "selections" (il-obj selections)))
                  (if feed (list (cons "segments" (il-arr (list (il-obj feed))))))))
)

;; The default name of a linear style: template, CCT, output and lens.
(defun il-linear-style-name (template choices)
  (il-trim (strcat (il-str (il-j template "code")) " " (il-str (il-get "cct" choices)) " "
                   (if (il-get "output" choices) (strcat (il-num->str (il-get "output" choices) 0) "lm") "") " "
                   (il-str (il-get "lens" choices))))
)

;; --- Extrusion kit styles ---------------------------------------------------------------------------
;; A kit template's "kit" object is the kit configurator's choices, precomputed by the portal: the
;; finishes (each with the profile it resolves to), lenses (with their transmission) and mountings it can
;; build, its defaults, per-kit counts and the tape templates listed as compatible. A kit style is a kit
;; (finish, lens, mounting) plus the tape built into it; the import saves a kit line (one kit per profile
;; stick) and a tape build.

(setq *il-kit-keys* '(("finish" "finishes" "finish") ("lens_appearance" "lenses" "lens")
                      ("mounting_method" "mountings" "mounting")))
(setq *il-kit-tape-families* '("LED Tape" "COB Tape"))

;; The {value, label, ...} entries of a kit template's LIST-KEY ("finishes", "lenses", "mountings").
(defun il-kit-choices (template list-key)
  (il-items (il-j (il-j template "kit") list-key))
)

;; The entry of LIST-KEY whose value is VALUE, or nil.
(defun il-kit-entry (template list-key value / found)
  (foreach entry (il-kit-choices template list-key)
    (if (and (null found) value (= (il-j entry "value") value)) (setq found entry))
  )
  found
)

;; A mounting entry labelled the way the drafter needs to know it: "(no accessory)" when it ships none.
(defun il-kit-mounting-entry (entry)
  (if (il-true-p (il-j entry "no_accessory"))
    (il-jset entry "label" (strcat (il-str (il-j entry "label")) " (no accessory)"))
    entry
  )
)

;; A finish entry labelled with the profile it builds.
(defun il-kit-finish-entry (entry)
  (if (il-j entry "profile")
    (il-jset entry "label" (strcat (il-str (il-j entry "label")) "  [" (il-str (il-j entry "profile")) "]"))
    entry
  )
)

;; The tape templates to offer for a kit: its compatible list (the catalog's order, the default first)
;; when it has one, else every LED and COB tape template in the catalog. Neon never goes in a kit.
(defun il-kit-tapes (catalog template / kit result item)
  (setq kit (il-j template "kit"))
  (if (il-true-p (il-j kit "tapes_verified"))
    (foreach row (il-items (il-j kit "tapes"))
      (if (and (member (il-j row "family") *il-kit-tape-families*)
               (setq item (il-cat-template catalog (il-j row "family") (il-j row "template"))))
        (setq result (cons item result))
      )
    )
    (foreach item (il-items (il-j catalog "templates"))
      (if (and (member (il-j item "family") *il-kit-tape-families*) (il-items (il-j item "variants")))
        (setq result (cons item result))
      )
    )
  )
  (reverse result)
)

;; Whether TAPE (a style's tape: family and template) is one KIT-TEMPLATE lists: "listed", "not_listed",
;; or "unverified" when the kit lists none; nil when the catalog has no kit choices for it.
(defun il-kit-tape-status (template tape / kit found)
  (setq kit (il-j template "kit"))
  (cond
    ((null kit) nil)
    ((not (il-true-p (il-j kit "tapes_verified"))) "unverified")
    (T
      (foreach row (il-items (il-j kit "tapes"))
        (if (and (= (il-j row "family") (il-j tape "family")) (= (il-j row "template") (il-j tape "template")))
          (setq found T)
        )
      )
      (if found "listed" "not_listed")
    )
  )
)

;; The choices of a kit style the catalog no longer offers, as ("finish Silver" ...); nil when every
;; chosen value is offered or the catalog has no kit choices. A value not chosen is not checked.
(defun il-kit-gone (template selections / gone value)
  (if (il-j template "kit")
    (foreach row *il-kit-keys*
      (setq value (il-j selections (car row)))
      (if (and value (null (il-kit-entry template (cadr row) value)))
        (setq gone (cons (strcat (caddr row) " " (il-str value)) gone))
      )
    )
  )
  (reverse gone)
)

;; A kit style: KIT template, CHOICES (("finish" . v) ("lens_appearance" . v) ("mounting_method" . v)),
;; TAPE (a tape style: its family, template and selections are kept) and LABEL. The selections are the
;; kit configurator's own keys, so the import builds it as a kit configured in the portal.
(defun il-kit-style (template choices tape label / selections)
  (foreach row *il-kit-keys*
    (if (il-get (car row) choices) (setq selections (append selections (list (cons (car row) (il-get (car row) choices))))))
  )
  (il-obj (list (cons "id" (strcat "kit:" label)) (cons "label" label) (cons "family" "Extrusion Kit")
                (cons "template" (il-j template "code")) (cons "selections" (il-obj selections))
                (cons "tape" (il-obj (list (cons "family" (il-j tape "family")) (cons "template" (il-j tape "template"))
                                           (cons "selections" (if (il-j tape "selections") (il-j tape "selections") (il-obj nil))))))))
)

;; The default name of a kit style: kit, finish and lens, then the tape template and its CCT and output.
(defun il-kit-style-name (template choices tape / sel parts)
  (setq sel (il-j tape "selections"))
  (setq parts (list (il-j template "code") (il-get "finish" choices) (il-get "lens_appearance" choices) "+"
                    (il-j tape "template") (il-j sel "cct") (il-j sel "output_level")))
  (il-join (vl-remove-if '(lambda (part) (or (null part) (= (il-str part) ""))) parts) " ")
)

;; Kits covering a run: whole profile sticks (the import's kit_quantity), at least one; nil without a
;; stick length. A run within a thousandth of an inch of whole sticks takes that many.
(defun il-kit-quantity (length-in stock-in)
  (if (and stock-in (> stock-in 0))
    (max 1 (il-ceil (- (/ (float length-in) stock-in) 1e-6)))
  )
)
;; Kits covering a run of LENGTH-IN in STYLE (an Extrusion Kit style), or nil (another style, an unknown
;; kit, a kit without a stick length).
(defun il-style-kits (catalog style length-in / template)
  (if (and length-in (= (il-j style "family") "Extrusion Kit")
           (setq template (il-cat-template catalog "Extrusion Kit" (il-j style "template"))))
    (il-kit-quantity length-in (il-j template "stock_length_in"))
  )
)

;; ", N kits" for a run tag, or "" when there is no count.
(defun il-kits-text (count)
  (cond ((null count) "") ((= count 1) ", 1 kit") (T (strcat ", " (itoa count) " kits")))
)

;; --- Template details (series, spec sheet, lengths, feed leads, power supplies, updated_on) ---------

;; The catalog template a style's details come from: a kit's tape template (its leads and supplies),
;; else the style's own template; nil for a custom style or one the catalog does not offer.
(defun il-style-meta-template (catalog style / source)
  (setq source (if (= (il-j style "family") "Extrusion Kit") (il-j style "tape") style))
  (if (and source (not (il-custom-p source)))
    (il-cat-template catalog (il-j source "family") (il-j source "template"))
  )
)

;; The standard feed lead lengths a style's template offers ({label, code, ft} entries with feet).
(defun il-style-feed-lengths (catalog style)
  (vl-remove-if-not '(lambda (entry) (il-j entry "ft"))
                    (il-items (il-j (il-style-meta-template catalog style) "feed_lengths")))
)

;; The catalog's drivers, the ones a style's template lists as compatible first (catalog order kept in each).
(defun il-drivers-for-style (catalog style / listed first rest)
  (setq listed (if style (il-items (il-j (il-style-meta-template catalog style) "compatible_psus"))))
  (foreach driver (il-items (il-j catalog "drivers"))
    (if (member (il-j driver "code") listed) (setq first (cons driver first)) (setq rest (cons driver rest)))
  )
  (append (reverse first) (reverse rest))
)

;; What a loaded catalog holds, for ILCATALOG: templates by kind, kits AutoCAD can build, run styles.
(defun il-catalog-summary (catalog / kits ready)
  (setq kits (il-items (il-j catalog "kit_templates"))
        ready (vl-remove-if-not '(lambda (kit) (il-j kit "kit")) kits))
  (strcat (itoa (length (il-items (il-j catalog "templates")))) " tape and neon templates, "
          (itoa (length (il-items (il-j catalog "fixture_templates")))) " linear templates, "
          (itoa (length kits)) " extrusion kits (" (itoa (length ready)) " ready to configure), "
          (itoa (length (il-items (il-j catalog "styles")))) " run styles")
)

;; The codes of templates changed after SINCE ("YYYY-MM-DD"), in catalog order; nil without SINCE.
(defun il-catalog-updated (catalog since / result)
  (if (and since (/= since ""))
    (foreach section '("templates" "fixture_templates" "kit_templates")
      (foreach item (il-items (il-j catalog section))
        (if (and (il-j item "updated_on") (> (il-j item "updated_on") (substr since 1 10)))
          (setq result (cons (il-str (il-j item "code")) result))
        )
      )
    )
  )
  (reverse result)
)

;; Rows (("TEMPLATE" "SPEC SHEET") (code url) ...) for the templates STYLES draw that have a spec sheet
;; link: each style's template, and a kit's tape template too. Each template once, in style order.
(defun il-spec-sheet-rows (catalog styles / seen rows template)
  (foreach style styles
    (if (not (il-custom-p style))
      (foreach source (list style (if (= (il-j style "family") "Extrusion Kit") (il-j style "tape")))
        (if (and source (setq template (il-cat-template catalog (il-j source "family") (il-j source "template")))
                 (il-j template "spec_sheet_url") (not (member (il-j template "code") seen)))
          (setq seen (cons (il-j template "code") seen)
                rows (cons (list (il-str (il-j template "code")) (il-str (il-j template "spec_sheet_url"))) rows))
        )
      )
    )
  )
  (if rows (cons '("TEMPLATE" "SPEC SHEET") (reverse rows)))
)

;; A length limit issue for a run's lit pieces (PIECES: their lengths in inches) against TEMPLATE's
;; min_length_in / max_length_in: (code text) for the shortest piece under the minimum, else the longest
;; over the maximum, else nil.
(defun il-length-limit (template pieces / low high shortest longest)
  (setq low (il-j template "min_length_in") high (il-j template "max_length_in"))
  (if pieces (setq shortest (apply 'min pieces) longest (apply 'max pieces)))
  (cond
    ((null pieces) nil)
    ((and low (< shortest low))
      (list "RUN_UNDER_MIN_LENGTH" (strcat "A piece is " (il-num->str shortest 2) " in; " (il-str (il-j template "code"))
                                           " is at least " (il-num->str low 2) " in")))
    ((and high (> longest high))
      (list "RUN_OVER_MAX_LENGTH" (strcat "A piece is " (il-num->str longest 2) " in; " (il-str (il-j template "code"))
                                          " is at most " (il-num->str high 2) " in")))
  )
)

;; A kit style the drawing can edit: one built in CAD (a saved preset is edited in the portal).
(defun il-kit-editable-p (style)
  (and style (= (il-j style "family") "Extrusion Kit") (not (il-starts-with (il-str (il-j style "id")) "preset:")))
)

;; OLD kit style rebuilt from new CHOICES, TAPE and LABEL, keeping OLD's id so its runs keep the style.
(defun il-kit-style-edit (old template choices tape label)
  (il-jset (il-kit-style template choices tape label) "id" (il-j old "id"))
)
