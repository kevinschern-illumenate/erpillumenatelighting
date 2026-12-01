;;; il-types.lsp -- ilLumenate CAD toolkit: fixture types (0.9.0): ILTYPE and ILAMEND.
;;;
;;; A fixture type is another manufacturer's fixture (downlight, pendant, sconce) drawn as a symbol
;;; block ILX-<CODE> (prefix ILX-, which the toolkit's own IL-* symbols never match). Its definition --
;;; the schedule line's fields as JSON -- lives in a hidden POINT (the carrier) INSIDE the block
;;; definition, XData kind TYPE with the JSON cut into numbered 250-character strings, so a type travels
;;; with COPYCLIP/PASTECLIP, WBLOCK and INSERT of drawings. The drawing keeps an index (XRECORD TYPES,
;;; code -> definition) that ILUPDATE rebuilds from the carriers (the carrier wins) and uses to give a
;;; block that lost its carrier its definition back. Instances are inserts of the block on E-LITE-FIXT
;;; with XData kind FIXTURE (id FX-0001..., type, self, room, placement details). The portal counts the
;;; instances: nothing here holds a quantity or a price.
;;;
;;; A symbol-size type is drawn in block units of UNIT_SCALE drawing units per paper inch and inserted
;;; at the symbol scale over it, so ILSETUP resizes it with the other symbols; a real-size type is drawn
;;; at true size and never scales. Block geometry keeps its drawing coordinates: the block's base point
;;; is the picked base point, so every entity kind (hatch, spline, ellipse, MTEXT...) copies unchanged.
;;; Only entget/entmod/entmake, tblnext/tblobjname and command-line prompts: LT 2024+ and Mac safe.

(setq *il-type-prefix* "ILX-" *il-fixture-layer* "E-LITE-FIXT")
(setq *il-types-cache* nil *il-fixture-ids* nil *il-fixture-from* 1)

;; Entity kinds a symbol may be made from (entmake takes their entget data back).
(setq *il-symbol-kinds* '("LINE" "ARC" "CIRCLE" "LWPOLYLINE" "TEXT" "MTEXT" "HATCH" "POINT" "ELLIPSE" "SPLINE"))

;; Groups an entity copied into a block definition must not carry: name, handle, owner and reactors,
;; layout, paper space flag, XData.
(setq *il-copy-drop* '(-1 -2 5 102 330 360 410 67 -3))

;; The schedule line's fields in the order ILTYPE asks them, with their prompts.
(setq *il-type-fields*
  '(("description" "Description") ("manufacturer_name" "Manufacturer") ("fixture_model_number" "Model number")
    ("trim_info" "Trim") ("housing_model_number" "Housing") ("driver_model_number" "Driver")
    ("lamp_info" "Lamp / light source") ("other_finish" "Finish") ("dimming_protocol" "Dimming protocol")
    ("input_voltage" "Input voltage") ("watts_each" "Watts each") ("third_party_drive" "Drive")
    ("spec_sheet_url" "Spec sheet URL") ("notes" "Notes")))
(setq *il-type-ask-keys* (mapcar 'car *il-type-fields*))

(setq *il-detail-labels*
  '(("label" "Label") ("mount" "Mounting (for example 9 ft AFF)") ("aim" "Aiming") ("circuit" "Circuit")
    ("zone" "Control zone") ("note" "Note")))

;; --- Blocks -------------------------------------------------------------------------------------

(defun il-type-block (code) (strcat *il-type-prefix* code))
(defun il-type-block-p (name) (and (= (type name) 'STR) (il-starts-with (strcase name) *il-type-prefix*)))

;; The entities of block definition NAME, in order (not its BLOCK or ENDBLK records).
(defun il-block-entities (name / ename data result)
  (if (setq ename (tblobjname "BLOCK" name))
    (while (and (setq ename (entnext ename)) (setq data (entget ename)) (/= (cdr (assoc 0 data)) "ENDBLK"))
      (setq result (cons ename result))
    )
  )
  (reverse result)
)

(defun il-block-base (name / data)
  (setq data (tblsearch "BLOCK" name))
  (if (and (listp data) (assoc 10 data)) (cdr (assoc 10 data)) '(0.0 0.0 0.0))
)

;; Every block definition's name.
(defun il-block-names (/ record result)
  (setq record (tblnext "BLOCK" T))
  (while record
    (setq result (cons (cdr (assoc 2 record)) result) record (tblnext "BLOCK"))
  )
  (reverse result)
)

;; The top-level inserts of block NAME (compared by name, so no wildcard in it can widen the search).
(defun il-block-inserts (name / ss index ename result)
  (if (setq ss (ssget "_X" '((0 . "INSERT"))))
    (progn
      (setq index 0)
      (repeat (sslength ss)
        (setq ename (ssname ss index) index (1+ index))
        (if (= (strcase (il-str (cdr (assoc 2 (entget ename))))) (strcase name)) (setq result (cons ename result)))
      )
    )
  )
  (reverse result)
)

;; DATA (an entity's entget) made fit for entmake inside a block definition: no handle, owner, layout,
;; reactors or XData; on layer 0 (so a fixture shows its own layer) unless KEEP-LAYER; a hatch loses its
;; associativity, an MTEXT its embedded column data, a nested insert its attributes.
(defun il-copy-data (data keep-layer / kind result stop)
  (setq kind (cdr (assoc 0 data)))
  (foreach group data
    (cond
      (stop)
      ((and (= kind "MTEXT") (= (car group) 101)) (setq stop T))
      ((member (car group) *il-copy-drop*))
      ((and (= (car group) 8) (not keep-layer)) (setq result (cons '(8 . "0") result)))
      ((and (= kind "HATCH") (= (car group) 71)) (setq result (cons '(71 . 0) result)))
      ((and (= kind "HATCH") (= (car group) 97)) (setq result (cons '(97 . 0) result)))
      ((and (= kind "INSERT") (= (car group) 66)) (setq result (cons '(66 . 0) result)))
      (T (setq result (cons group result)))
    )
  )
  (reverse result)
)

;; Entity data of block NAME to copy into another definition: not a type carrier or the TYPE tag (the new
;; definition adds its own). ADOPT (another maker's block) also leaves out attribute definitions and keeps
;; the block's own layers.
(defun il-block-datas (name adopt / data kind result)
  (foreach ename (il-block-entities name)
    (setq data (entget ename) kind (cdr (assoc 0 data)))
    (cond
      ((and (= kind "POINT") (il-kind ename)))
      ((and (= kind "ATTDEF") (or adopt (= (strcase (il-str (cdr (assoc 2 data)))) "TYPE"))))
      ((member kind '("ATTRIB" "SEQEND")))
      (T (setq result (cons (il-copy-data data adopt) result)))
    )
  )
  (reverse result)
)

;; --- Carriers and the drawing's types --------------------------------------------------------------

;; A type's definition as its carrier keeps it (the symbol is read from the block each time).
(defun il-type-stored (defn) (il-jdrop defn "symbol"))

;; The carrier's XData group (-3 ("ILLUMENATE" (1000 . key) (1000 . value) ...)): kind, schema version,
;; code, the number of JSON pieces "n" and the pieces "j1".."jN" (each at most 250 characters).
(defun il-type-xdata (defn / chunks index pairs)
  (setq chunks (il-chunks (il-json-text (il-type-stored defn)) 250) index 0)
  (setq pairs (list (cons "kind" "TYPE") (cons "sv" (itoa *il-xdata-schema*)) (cons "code" (il-j defn "code"))
                    (cons "n" (itoa (length chunks)))))
  (foreach chunk chunks
    (setq index (1+ index) pairs (append pairs (list (cons (strcat "j" (itoa index)) chunk))))
  )
  (list -3 (cons *il-app* (apply 'append (mapcar '(lambda (pair) (list (cons 1000 (car pair)) (cons 1000 (cdr pair)))) pairs))))
)

;; The definition in a carrier's XData PAIRS (il-xget), or nil.
(defun il-type-from-xdata (pairs / count index parts defn)
  (if (= (il-get "kind" pairs) "TYPE")
    (progn
      (setq count (atoi (il-str (il-get "n" pairs))) index 1)
      (while (<= index count)
        (setq parts (cons (il-str (il-get (strcat "j" (itoa index)) pairs)) parts) index (1+ index))
      )
      (setq defn (il-json-parse (apply 'strcat (reverse parts))))
      (if (and (il-obj-p defn) (il-type-code-p (il-j defn "code"))) defn)
    )
  )
)

(defun il-carrier-p (ename)
  (and (= (cdr (assoc 0 (entget ename))) "POINT") (= (il-kind ename) "TYPE"))
)

;; The carrier POINT in block NAME, or nil.
(defun il-type-carrier (name / found)
  (foreach ename (il-block-entities name)
    (if (and (null found) (il-carrier-p ename)) (setq found ename))
  )
  found
)

(defun il-type-of-block (name / carrier)
  (if (setq carrier (il-type-carrier name)) (il-type-from-xdata (il-xget carrier)))
)

;; What two carriers must agree on to be one type: the schedule line's keys.
(defun il-type-core (defn) (il-obj (mapcar '(lambda (key) (cons key (il-j defn key))) *il-type-keys*)))
(defun il-type-same-p (a b) (= (il-json-text (il-type-core a)) (il-json-text (il-type-core b))))

;; The drawing's types from the carriers in ILX- blocks, cached for the command:
;; (((code block definition) ...) ((BLOCK-NAME . code) ...) conflicts), sorted by code. Where carriers in
;; two blocks claim one code, the block named ILX-<code> wins (else the first found); when their data
;; differ the code is a TYPE_CONFLICT.
(defun il-type-scan (/ entries blocks conflicts defn code held)
  (if (null *il-types-cache*)
    (progn
      (foreach name (il-block-names)
        (if (and (il-type-block-p name) (setq defn (il-type-of-block name)))
          (progn
            (setq code (il-j defn "code") blocks (cons (cons (strcase name) code) blocks) held (assoc code entries))
            (cond
              ((null held) (setq entries (cons (list code name defn) entries)))
              (T
                (if (and (not (il-type-same-p defn (caddr held))) (not (member code conflicts)))
                  (setq conflicts (cons code conflicts))
                )
                (if (= (strcase name) (strcase (il-type-block code)))
                  (setq entries (subst (list code name defn) held entries))
                )
              )
            )
          )
        )
      )
      (setq *il-types-cache*
        (list (vl-sort entries '(lambda (a b) (< (car a) (car b)))) blocks (reverse conflicts) T))
    )
  )
  *il-types-cache*
)

(defun il-fixture-types () (mapcar 'caddr (car (il-type-scan))))
(defun il-type-def (code / entry) (if (setq entry (assoc code (car (il-type-scan)))) (caddr entry)))
(defun il-type-conflicts () (caddr (il-type-scan)))

;; The block that holds CODE's definition (ILX-<code> unless only a renamed block does).
(defun il-type-block-of (code / entry)
  (if (setq entry (assoc code (car (il-type-scan)))) (cadr entry) (il-type-block code))
)

;; The type code block NAME's carrier gives, or nil.
(defun il-block-code (name / pair)
  (if (and name (setq pair (assoc (strcase name) (cadr (il-type-scan))))) (cdr pair))
)

;; Define block NAME (base point BASE) from entity data DATAS, with the type's carrier and, when the type
;; shows one, a TYPE tag. Entmake of an existing name redefines it. Returns the kinds entmake refused.
(defun il-type-define (name base datas defn / failed)
  (regapp *il-app*)
  (entmake (list '(0 . "BLOCK") (cons 2 name) '(70 . 0) (cons 10 base)))
  (foreach data datas
    (if (not (entmake data)) (setq failed (cons (cdr (assoc 0 data)) failed)))
  )
  (if (il-true-p (il-j defn "show_tag")) (entmake (il-type-tag-data base defn)))
  (entmake (list '(0 . "POINT") '(8 . "0") '(60 . 1) (cons 10 base) (il-type-xdata defn)))
  (entmake '((0 . "ENDBLK")))
  (setq *il-types-cache* nil)
  (reverse failed)
)

;; A constant attribute showing the code just above and right of the base point (no ATTRIB per insert).
(defun il-type-tag-data (base defn / height)
  (setq height (* 0.09375 (if (il-type-real-p defn) (il-symbol-scale) (il-type-unit defn))))
  (list '(0 . "ATTDEF") '(8 . "0") (list 10 (+ (car base) height) (+ (cadr base) height) 0.0) (cons 40 height)
        (cons 1 (il-j defn "code")) '(3 . "TYPE") '(2 . "TYPE") '(70 . 2))
)

;; Write DEFN into its carrier (a block that lost its carrier is defined again with one), then the index.
(defun il-type-save (defn / name carrier)
  (setq name (il-type-block-of (il-j defn "code")) carrier (il-type-carrier name))
  (regapp *il-app*)
  (if carrier
    (progn
      (entmod (append (vl-remove-if '(lambda (group) (= (car group) -3)) (entget carrier)) (list (il-type-xdata defn))))
      (setq *il-types-cache* nil)
    )
    (il-type-define name (il-block-base name) (il-block-datas name nil) defn)
  )
  (il-types-store)
  defn
)

;; The TYPES index (code -> definition), stored when it changed.
(defun il-types-store (/ index old)
  (setq index (il-obj (mapcar '(lambda (defn) (cons (il-j defn "code") (il-type-stored defn))) (il-fixture-types)))
        old (il-fetch-json "TYPES"))
  (if (and (or old (cdr index)) (/= (il-json-text index) (il-json-text old))) (il-store-json "TYPES" index))
  index
)

;; An ILX-<code> block the index knows but whose carrier is gone (edited away) gets it back from the index.
(defun il-type-restore (/ name data)
  (foreach pair (cdr (il-fetch-json "TYPES"))
    (setq name (il-type-block (car pair)) data (tblsearch "BLOCK" name))
    (if (and data (listp data) (il-obj-p (cdr pair)) (null (il-block-code name)) (null (il-type-retired-p name)))
      (progn
        (il-type-define name (il-block-base name) (il-block-datas name nil) (cdr pair))
        (princ (strcat "\nFixture type " (car pair) ": its definition was put back in " name " from the drawing's index."))
      )
    )
  )
)

(defun il-type-retired-p (name)
  (vl-some '(lambda (ename) (= (il-kind ename) "RETIRED")) (il-block-entities name))
)

;; Delete a type with no fixtures: its carrier is retired (so nothing brings it back) and the block purged.
(defun il-type-retire (defn / name carrier)
  (setq name (il-type-block-of (il-j defn "code")) carrier (il-type-carrier name))
  (if carrier
    (entmod (append (vl-remove-if '(lambda (group) (= (car group) -3)) (entget carrier))
                    (list (list -3 (list *il-app* (cons 1000 "kind") (cons 1000 "RETIRED"))))))
  )
  (setq *il-types-cache* nil)
  (command "_.-PURGE" "_Blocks" name "_No")
  (il-types-store)
  (princ (strcat "\nFixture type " (il-j defn "code") " deleted."))
)

;; --- Sizes and symbols ----------------------------------------------------------------------------

(defun il-type-real-p (defn) (= (il-j defn "size_rule") "real"))

;; Block units per paper inch of a symbol-size type (1 when unset).
(defun il-type-unit (defn / unit)
  (setq unit (il-number (il-j defn "unit_scale")))
  (if (and unit (> unit 0)) (float unit) 1.0)
)

;; The insert scale of a new instance: 1 for real size, else the symbol scale over the block's units.
(defun il-type-insert-scale (defn)
  (if (il-type-real-p defn) 1.0 (/ (float (il-symbol-scale)) (il-type-unit defn)))
)

;; DATA (an insert) with its X, Y and Z scale set to SCALE, a mirrored axis kept mirrored.
(defun il-scaled-insert (data scale)
  (foreach code '(41 42 43)
    (setq data (il-set-group code (if (minusp (il-num-or-0 (cdr (assoc code data)))) (- scale) scale) data))
  )
  data
)

(defun il-symbol-point (point base unit)
  (il-arr (list (il-round-py (/ (- (car point) (car base)) unit) 4) (il-round-py (/ (- (cadr point) (cadr base)) unit) 4)))
)

(defun il-rad->deg (radians) (il-round-py (/ (* radians 360.0) *il-two-pi*) 4))

;; A block entity as plain symbol geometry (ilq IlqSymbolEntity), relative to BASE in UNIT block units
;; per symbol unit; nil for kinds the package does not carry (and hidden or upside-down ones).
(defun il-symbol-item (data base unit / kind points radius height text)
  (setq kind (cdr (assoc 0 data)))
  (cond
    ((equal (cdr (assoc 60 data)) 1) nil)
    ((and (assoc 210 data) (< (cadddr (assoc 210 data)) 0)) nil)
    ((= kind "LINE")
      (il-obj (list '("kind" . "line") (cons "a" (il-symbol-point (cdr (assoc 10 data)) base unit))
                    (cons "b" (il-symbol-point (cdr (assoc 11 data)) base unit)))))
    ((and (member kind '("CIRCLE" "ARC")) (> (setq radius (il-round-py (/ (cdr (assoc 40 data)) unit) 4)) 0))
      (il-obj (append (list (cons "kind" (if (= kind "ARC") "arc" "circle")) (cons "c" (il-symbol-point (cdr (assoc 10 data)) base unit))
                            (cons "r" radius))
                      (if (= kind "ARC") (list (cons "start" (il-rad->deg (cdr (assoc 50 data)))) (cons "end" (il-rad->deg (cdr (assoc 51 data)))))))))
    ((= kind "LWPOLYLINE")
      (setq points (mapcar '(lambda (group) (il-symbol-point (cdr group) base unit))
                           (vl-remove-if-not '(lambda (group) (= (car group) 10)) data)))
      (if (and (>= (length points) 2) (<= (length points) 500))
        (il-obj (list '("kind" . "pline") (cons "points" (il-arr points))
                      (cons "closed" (il-bool (= 1 (logand 1 (il-num-or-0 (cdr (assoc 70 data))))))))))
    )
    ((and (= kind "TEXT") (/= (setq text (il-str (cdr (assoc 1 data)))) "")
          (> (setq height (il-round-py (/ (cdr (assoc 40 data)) unit) 4)) 0))
      (il-obj (list '("kind" . "text") (cons "at" (il-symbol-point (cdr (assoc 10 data)) base unit)) (cons "height" height)
                    (cons "text" (substr text 1 250)) (cons "rotation" (il-rad->deg (il-num-or-0 (cdr (assoc 50 data))))))))
  )
)

;; The symbol of DEFN's block: {entities: [...]} (at most 500), or nil when it has no plain geometry.
(defun il-type-symbol (defn / name base unit item entities)
  (setq name (il-type-block-of (il-j defn "code")) base (il-block-base name)
        unit (if (il-type-real-p defn) 1.0 (il-type-unit defn)))
  (foreach ename (il-block-entities name)
    (if (and (< (length entities) 500) (setq item (il-symbol-item (entget ename) base unit)))
      (setq entities (cons item entities))
    )
  )
  (if entities (il-obj (list (cons "entities" (il-arr (reverse entities))))))
)

(defun il-symbol-xy (value / items)
  (setq items (il-items value))
  (if (and (numberp (car items)) (numberp (cadr items))) (list (float (car items)) (float (cadr items)) 0.0))
)

;; Entity data for a library symbol ({entities}), relative to 0,0 on layer 0. Bad items are left out.
(defun il-symbol-datas (shape / kind a b r h points result)
  (foreach item (il-items (il-j shape "entities"))
    (setq kind (il-j item "kind") r (il-number (il-j item "r")) h (il-number (il-j item "height")))
    (cond
      ((and (= kind "line") (setq a (il-symbol-xy (il-j item "a"))) (setq b (il-symbol-xy (il-j item "b"))))
        (setq result (cons (list '(0 . "LINE") '(8 . "0") (cons 10 a) (cons 11 b)) result)))
      ((and (= kind "circle") (setq a (il-symbol-xy (il-j item "c"))) r (> r 0))
        (setq result (cons (list '(0 . "CIRCLE") '(8 . "0") (cons 10 a) (cons 40 (float r))) result)))
      ((and (= kind "arc") (setq a (il-symbol-xy (il-j item "c"))) r (> r 0)
            (numberp (il-j item "start")) (numberp (il-j item "end")))
        (setq result (cons (list '(0 . "ARC") '(8 . "0") (cons 10 a) (cons 40 (float r))
                                 (cons 50 (/ (* (il-j item "start") *il-two-pi*) 360.0)) (cons 51 (/ (* (il-j item "end") *il-two-pi*) 360.0)))
                           result)))
      ((and (= kind "pline") (setq points (vl-remove nil (mapcar 'il-symbol-xy (il-items (il-j item "points"))))) (cdr points))
        (setq result (cons (append (list '(0 . "LWPOLYLINE") '(100 . "AcDbEntity") '(8 . "0") '(100 . "AcDbPolyline")
                                         (cons 90 (length points)) (cons 70 (if (il-true-p (il-j item "closed")) 1 0)))
                                   (mapcar '(lambda (p) (list 10 (car p) (cadr p))) points))
                           result)))
      ((and (= kind "text") (setq a (il-symbol-xy (il-j item "at"))) h (> h 0) (not (il-blank-p (il-j item "text"))))
        (setq result (cons (list '(0 . "TEXT") '(8 . "0") (cons 10 a) (cons 40 (float h)) (cons 1 (il-j item "text"))
                                 (cons 50 (/ (* (il-num-or-0 (il-j item "rotation")) *il-two-pi*) 360.0)))
                           result)))
    )
  )
  (reverse result)
)

;; A circle with a cross: the symbol of a library type that has none (0.1 paper inch, or 3 in real size).
(defun il-default-datas (real / r)
  (setq r (if real 3.0 0.1))
  (list (list '(0 . "CIRCLE") '(8 . "0") '(10 0.0 0.0 0.0) (cons 40 r))
        (list '(0 . "LINE") '(8 . "0") (list 10 (- r) 0.0 0.0) (list 11 r 0.0 0.0))
        (list '(0 . "LINE") '(8 . "0") (list 10 0.0 (- r) 0.0) (list 11 0.0 r 0.0)))
)

;; --- Fixtures -------------------------------------------------------------------------------------

(defun il-ensure-fixture-layer ()
  (foreach row *il-asset-layers* (if (= (car row) *il-fixture-layer*) (il-ensure-layer row)))
)

;; The next free fixture id (FX-0001...), remembered for the rest of the command.
(defun il-take-fixture-id (/ number)
  (if (null *il-fixture-ids*)
    (setq *il-fixture-ids* (cons "" (mapcar '(lambda (ename) (il-str (il-get "id" (il-xget ename)))) (il-entities "FIXTURE")))
          *il-fixture-from* 1)
  )
  (setq number (il-next-fixture-number *il-fixture-ids* *il-fixture-from*))
  (setq *il-fixture-ids* (cons (il-fixture-id number) *il-fixture-ids*) *il-fixture-from* (1+ number))
  (il-fixture-id number)
)

;; The type code of a fixture insert: its block's carrier code, else its XData type.
(defun il-fixture-code (ename)
  (cond ((il-block-code (cdr (assoc 2 (entget ename))))) (T (il-get "type" (il-xget ename))))
)

(defun il-fixture-from-entity (ename / x data point rotation result)
  (setq x (il-xget ename) data (entget ename) point (cdr (assoc 10 data)) rotation (cdr (assoc 50 data)))
  (setq result (list (cons "ename" ename) (cons "id" (il-get "id" x)) (cons "type" (il-fixture-code ename))
                     (cons "handle" (il-handle ename)) (cons "room" (il-get "room" x)) (cons "layout" (cdr (assoc 410 data)))
                     (cons "at" (list (car point) (cadr point)))
                     (cons "rotation" (if (numberp rotation) (/ (* rotation 360.0) *il-two-pi*) 0.0))))
  (foreach row *il-fixture-details* (setq result (append result (list (cons (car row) (il-get (car row) x))))))
  result
)

(defun il-model-fixtures ()
  (vl-sort (mapcar 'il-fixture-from-entity (il-entities "FIXTURE"))
           '(lambda (a b) (< (il-str (il-get "id" a)) (il-str (il-get "id" b)))))
)

;; The types with their symbols, as the model and the package see them.
(defun il-model-fixture-types ()
  (mapcar '(lambda (defn / shape) (if (setq shape (il-type-symbol defn)) (il-jset defn "symbol" shape) defn)) (il-fixture-types))
)

(defun il-type-instances (code)
  (vl-remove-if-not '(lambda (ename) (= (il-fixture-code ename) code)) (il-entities "FIXTURE"))
)

;; Place a fixture of DEFN at POINT, ROTATION radians; returns the insert.
(defun il-place-fixture (defn point rotation / scale ename)
  (setq scale (il-type-insert-scale defn))
  (entmake (append (list '(0 . "INSERT") (cons 8 *il-fixture-layer*) (cons 2 (il-type-block-of (il-j defn "code"))) (cons 10 point)
                         (cons 41 scale) (cons 42 scale) (cons 43 scale) (cons 50 (if rotation rotation 0.0)))
                   (if *il-layout* (list (cons 410 *il-layout*)))))
  (setq ename (entlast))
  (il-xset ename (list (cons "kind" "FIXTURE") (cons "id" (il-take-fixture-id)) (cons "type" (il-j defn "code"))
                       (cons "self" (il-handle ename)) (cons "room" (il-room-at point))))
  ename
)

;; Make fixture ENAME one of DEFN: its block and type; a symbol-size target takes the symbol scale.
(defun il-fixture-retype (ename defn / data old)
  (setq data (entget ename) old (il-type-def (il-fixture-code ename)))
  (setq data (il-set-group 2 (il-type-block-of (il-j defn "code")) data))
  (if (not (and (il-type-real-p defn) old (il-type-real-p old)))
    (setq data (il-scaled-insert data (il-type-insert-scale defn)))
  )
  (entmod data)
  (entupd ename)
  (il-xupdate ename (list (cons "type" (il-j defn "code"))))
)

;; Another maker's block insert ENAME made a fixture of DEFN: a new insert in its place (same point,
;; scale, rotation and layout, on E-LITE-FIXT, no attributes), the old one erased.
(defun il-convert-insert (ename defn / data made)
  (setq data (entget ename))
  (entmake (append (list '(0 . "INSERT") (cons 8 *il-fixture-layer*) (cons 2 (il-type-block-of (il-j defn "code"))))
                   (vl-remove nil (mapcar '(lambda (code) (assoc code data)) '(10 41 42 43 50 210 410)))))
  (setq made (entlast))
  (entdel ename)
  (il-xset made (list (cons "kind" "FIXTURE") (cons "id" (il-take-fixture-id)) (cons "type" (il-j defn "code"))
                      (cons "self" (il-handle made)) (cons "room" (il-room-at (cdr (assoc 10 data))))))
  made
)

;; ILUPDATE for fixtures: a lost carrier comes back from the index, a bare INSERT of an ILX- block
;; becomes a fixture of its type (on E-LITE-FIXT), every fixture follows its block's type and its room,
;; and the index is rebuilt from the carriers. Returns how many inserts were adopted.
(defun il-update-fixtures (verbose / ss index ename data x code rooms room count)
  (setq *il-fixture-ids* nil count 0)
  (il-type-restore)
  (setq rooms (il-rooms-index))
  (if (setq ss (ssget "_X" (list '(0 . "INSERT") (cons 2 (strcat *il-type-prefix* "*")))))
    (progn
      (setq index 0)
      (repeat (sslength ss)
        (setq ename (ssname ss index) index (1+ index) data (entget ename) x (il-xget ename))
        (setq code (il-block-code (cdr (assoc 2 data))) room (car (il-room-in rooms (cdr (assoc 10 data)))))
        (cond
          ((and code (null (il-get "kind" x)))
            (il-ensure-fixture-layer)
            (entmod (il-set-group 8 *il-fixture-layer* data))
            (il-xset ename (list (cons "kind" "FIXTURE") (cons "id" (il-take-fixture-id)) (cons "type" code)
                                 (cons "self" (il-handle ename)) (cons "room" room)))
            (if verbose (princ (strcat "\nInsert of " (cdr (assoc 2 data)) " is now fixture " (il-get "id" (il-xget ename)) ".")))
            (setq count (1+ count))
          )
          ((= (il-get "kind" x) "FIXTURE")
            (if (or (and code (/= code (il-get "type" x))) (/= (il-str room) (il-str (il-get "room" x))))
              (il-xupdate ename (list (cons "type" (if code code (il-get "type" x))) (cons "room" room)))
            )
          )
        )
      )
    )
  )
  (il-types-store)
  count
)

;; Resize symbol-size fixtures by FACTOR (ILSETUP); real-size ones keep their size.
(defun il-rescale-fixtures (factor / ss index ename data defn count)
  (setq count 0)
  (if (setq ss (ssget "_X" (list '(0 . "INSERT") (cons 2 (strcat *il-type-prefix* "*")))))
    (progn
      (setq index 0)
      (repeat (sslength ss)
        (setq ename (ssname ss index) index (1+ index) data (entget ename))
        (if (and (setq defn (il-type-def (il-block-code (cdr (assoc 2 data))))) (not (il-type-real-p defn)))
          (progn
            (foreach code '(41 42 43)
              (if (assoc code data) (setq data (subst (cons code (* factor (cdr (assoc code data)))) (assoc code data) data)))
            )
            (entmod data)
            (entupd ename)
            (setq count (1+ count))
          )
        )
      )
    )
  )
  count
)

;; Fixtures in block definitions (an ILX- insert nested in another block, or in an associative array):
;; ((("block" . name) ("type" . code)) ...). They are not counted.
(defun il-nested-fixtures (/ data result)
  (foreach name (il-block-names)
    (if (not (or (il-starts-with (strcase name) "*MODEL_SPACE") (il-starts-with (strcase name) "*PAPER_SPACE")))
      (foreach ename (il-block-entities name)
        (setq data (entget ename))
        (if (and (= (cdr (assoc 0 data)) "INSERT") (il-type-block-p (cdr (assoc 2 data))))
          (setq result (cons (list (cons "block" name)
                                   (cons "type" (cond ((il-block-code (cdr (assoc 2 data)))) (T (substr (cdr (assoc 2 data)) 5)))))
                             result))
        )
      )
    )
  )
  (reverse result)
)

;; The fixtures in selection set SS (of type CODE when given).
(defun il-fixtures-of (ss code / index ename result)
  (if ss
    (progn
      (setq index 0)
      (repeat (sslength ss)
        (setq ename (ssname ss index) index (1+ index))
        (if (and (= (il-kind ename) "FIXTURE") (or (null code) (= (il-fixture-code ename) code))) (setq result (cons ename result)))
      )
    )
  )
  (reverse result)
)

(defun il-select-fixtures (code)
  (il-fixtures-of (ssget (list '(0 . "INSERT") (cons 2 (strcat *il-type-prefix* "*")))) code)
)

;; --- Prompts --------------------------------------------------------------------------------------
;; il-ask-fields binds DEFN (the answers so far), CLEARED (fields cleared with "-") and STRICT (a type:
;; the model number is required); the il-ask-* helpers below read and set them (dynamic scope).

(defun il-field-set (key value)
  (setq defn (il-jset defn key value) cleared (vl-remove key cleared))
)

(defun il-field-clear (key)
  (setq defn (il-jdrop defn key))
  (if (not (member key cleared)) (setq cleared (append cleared (list key))))
)

(defun il-field-label (key) (cadr (assoc key *il-type-fields*)))

;; Free text for KEY: Enter keeps the current value (or skips), "-" clears it unless REQUIRED; at most SIZE
;; characters (a spec sheet link must be http(s)://).
(defun il-ask-type-text (key label size required / current answer done)
  (setq current (il-str (il-j defn key)))
  (while (not done)
    (setq answer (il-trim (getstring T (strcat "\n" label
                                               (cond ((/= current "") (strcat " <" current (if required ">" ">, - clears")))
                                                     (required "")
                                                     (T " (Enter skips)"))
                                               ": "))))
    (cond
      ((= answer "")
        (if (and required (= current "")) (princ (strcat "\n" label " is needed for the schedule line.")) (setq done T)))
      ((= answer "-")
        (if required
          (princ (strcat "\n" label " is needed; type another, or press Enter to keep it."))
          (progn (il-field-clear key) (setq done T))
        )
      )
      ((> (strlen answer) size) (princ (strcat "\nAt most " (itoa size) " characters.")))
      ((and (= key "spec_sheet_url") (not (il-url-p answer)))
        (princ "\nType the whole link, starting http:// or https:// (no spaces)."))
      (T (il-field-set key answer) (setq done T))
    )
  )
  (il-j defn key)
)

(defun il-recent-makers (/ text)
  (setq text (getenv "ILLUMENATE_MAKERS"))
  (if (and text (/= text "")) (il-split text "|"))
)

;; Remember MAKER first among the last 10 manufacturers used (per user, like the catalog path).
(defun il-remember-maker (maker / makers kept)
  (setq maker (il-replace-all maker "|" "/") makers (cons maker (vl-remove maker (il-recent-makers))))
  (repeat (min 10 (length makers)) (setq kept (cons (car makers) kept) makers (cdr makers)))
  (setenv "ILLUMENATE_MAKERS" (il-join (reverse kept) "|"))
)

;; The manufacturer (required): typed, or the number of one of the last 10 used.
(defun il-ask-maker (/ makers current answer number done index)
  (setq makers (il-recent-makers) current (il-str (il-j defn "manufacturer_name")) index 0)
  (if makers
    (princ (strcat "\nRecent manufacturers: "
                   (il-join (mapcar '(lambda (maker) (setq index (1+ index)) (strcat (itoa index) ". " maker)) makers) "  ")))
  )
  (while (not done)
    (setq answer (il-trim (getstring T (strcat "\nManufacturer" (if makers " (or the number of a recent one)" "")
                                               (if (/= current "") (strcat " <" current ">") "") ": "))))
    (setq number (if (and (/= answer "") (= answer (itoa (atoi answer)))) (atoi answer)))
    (cond
      ((= answer "") (if (= current "") (princ "\nThe manufacturer is needed for the schedule line.") (setq done T)))
      ((and number (> number 0) (<= number (length makers)))
        (il-field-set "manufacturer_name" (nth (1- number) makers)) (setq done T))
      ((= answer "-") (princ "\nThe manufacturer is needed; type another, or press Enter to keep it."))
      ((> (strlen answer) 140) (princ "\nAt most 140 characters."))
      (T (il-field-set "manufacturer_name" answer) (setq done T))
    )
  )
  (il-remember-maker (il-j defn "manufacturer_name"))
)

;; The catalog's dimming protocol names (strings, or objects with value, name or label), if it lists them.
(defun il-dimming-names (catalog / result)
  (foreach item (il-items (il-j catalog "dimming_protocols"))
    (setq result (cons (cond ((= (type item) 'STR) item) ((il-j item "value")) ((il-j item "name")) ((il-j item "label"))) result))
  )
  (vl-remove nil (reverse result))
)

;; The dimming protocol: picked from the catalog's list (which is also the portal's third-party dimming),
;; else typed.
(defun il-ask-dimming (catalog / names current at choice)
  (setq names (il-dimming-names catalog) current (il-j defn "dimming_protocol"))
  (if (null names)
    (progn
      (il-ask-type-text "dimming_protocol" "Dimming protocol" 140 nil)
      (if (and (null (il-j defn "dimming_protocol")) (il-j defn "third_party_dimming")) (il-field-clear "third_party_dimming"))
    )
    (progn
      (setq at (vl-position current names))
      (setq choice (il-choose (strcat "Dimming protocol" (if (and current (null at)) (strcat " (now " current "; Enter keeps it)") ""))
                              (append names '("None")) (cond (at (1+ at)) ((null current) (1+ (length names))))))
      (cond
        ((null choice))
        ((= choice "None")
          (if current (il-field-clear "dimming_protocol"))
          (if (il-j defn "third_party_dimming") (il-field-clear "third_party_dimming")))
        (T (il-field-set "dimming_protocol" choice) (il-field-set "third_party_dimming" choice))
      )
    )
  )
)

;; Input voltage from the portal's list; sets the text, the volts and the voltage class (48 V or less is
;; Low Voltage).
(defun il-ask-voltage (/ current answer volts done)
  (setq current (il-number (il-j defn "input_voltage_v")))
  (while (not done)
    (setq answer (il-trim (getstring (strcat "\nInput voltage [12/24/48/120/208/240/277]"
                                             (if current (strcat " <" (il-num->str current 2) ">, - clears") " (Enter skips)") ": "))))
    (setq volts (il-parse-number answer))
    (cond
      ((= answer "") (setq done T))
      ((= answer "-") (foreach key '("input_voltage" "input_voltage_v" "voltage_class") (il-field-clear key)) (setq done T))
      ((il-type-volts-p volts)
        (setq volts (fix volts))
        (il-field-set "input_voltage" (itoa volts))
        (il-field-set "input_voltage_v" volts)
        (il-field-set "voltage_class" (il-voltage-class volts))
        (setq done T))
      (T (princ "\nPick 12, 24, 48, 120, 208, 240 or 277; Enter skips, - clears."))
    )
  )
)

(defun il-ask-watts (/ current answer watts done)
  (setq current (il-number (il-j defn "watts_each")))
  (while (not done)
    (setq answer (il-trim (getstring (strcat "\nWatts each" (if current (strcat " <" (il-num->str current 2) ">, - clears") " (Enter skips)") ": "))))
    (setq watts (il-parse-number answer))
    (cond
      ((= answer "") (setq done T))
      ((= answer "-") (il-field-clear "watts_each") (setq done T))
      ((and watts (> watts 0) (<= watts *il-type-max-watts*)) (il-field-set "watts_each" watts) (setq done T))
      (T (princ "\nType more than 0 and at most 2000 W; Enter skips, - clears."))
    )
  )
)

;; Drive: CV, CC (then its current in mA, 1 to 10000) or Integral Driver.
(defun il-ask-drive (/ current answer drive ma done)
  (setq current (il-j defn "third_party_drive"))
  (while (not done)
    (setq answer (strcase (il-trim (getstring (strcat "\nDrive [CV/CC/Integral driver]"
                                                      (if current (strcat " <" current ">, - clears") " (Enter skips)") ": ")))))
    (cond
      ((= answer "") (setq drive current done T))
      ((= answer "-") (il-field-clear "third_party_drive") (setq drive nil done T))
      ((member answer '("CV" "CC")) (setq drive answer done T))
      ((il-starts-with answer "I") (setq drive "Integral Driver" done T))
      (T (princ "\nType CV, CC or I (integral driver); Enter skips, - clears."))
    )
  )
  (if drive (il-field-set "third_party_drive" drive))
  (if (= drive "CC")
    (progn
      (setq current (il-number (il-j defn "third_party_ma")) done nil)
      (while (not done)
        (setq answer (il-trim (getstring (strcat "\nDrive current, mA (1 to 10000)" (if current (strcat " <" (il-num->str current 2) ">") "") ": "))))
        (setq ma (il-parse-number answer))
        (cond
          ((and (= answer "") current) (setq done T))
          ((and ma (> ma 0) (<= ma *il-type-max-ma*)) (il-field-set "third_party_ma" ma) (setq done T))
          (T (princ "\nA constant-current fixture needs its current: more than 0 and at most 10000 mA."))
        )
      )
    )
    (if (il-j defn "third_party_ma") (il-field-clear "third_party_ma"))
  )
)

(defun il-ask-field (key catalog)
  (cond
    ((= key "manufacturer_name") (il-ask-maker))
    ((= key "fixture_model_number") (il-ask-type-text key "Model number" 140 strict))
    ((= key "dimming_protocol") (il-ask-dimming catalog))
    ((= key "input_voltage") (il-ask-voltage))
    ((= key "watts_each") (il-ask-watts))
    ((= key "third_party_drive") (il-ask-drive))
    ((= key "notes") (il-ask-type-text key "Notes" 1000 nil))
    ((= key "spec_sheet_url") (il-ask-type-text key "Spec sheet URL" 500 nil))
    (T (il-ask-type-text key (il-field-label key) 140 nil))
  )
)

;; Ask the fields KEYS of DEFN in ILTYPE's order (Enter skips or keeps, "-" clears); returns DEFN with the
;; answers and its "cleared" list. STRICT (a fixture type) needs a model number as well as a manufacturer.
(defun il-ask-fields (defn keys catalog strict / cleared)
  (setq cleared (il-items (il-j defn "cleared")))
  (foreach row *il-type-fields*
    (if (member (car row) keys) (il-ask-field (car row) catalog))
  )
  (if cleared (il-jset defn "cleared" (il-arr cleared)) (il-jdrop defn "cleared"))
)

;; How a field reads in the Variant list.
(defun il-field-text (key / value)
  (setq value (cond ((= key "input_voltage") (il-j defn "input_voltage_v"))
                    ((and (= key "third_party_drive") (il-j defn "third_party_ma"))
                      (strcat (il-str (il-j defn key)) " " (il-str (il-j defn "third_party_ma")) " mA"))
                    (T (il-j defn key))))
  (if (il-blank-p value) "-" (il-str value))
)

;; A variant asks only what differs: pick a field, answer it, until Enter.
(defun il-ask-changed (defn catalog / cleared strict labels choice done)
  (setq cleared (il-items (il-j defn "cleared")) strict T)
  (while (not done)
    (setq labels (mapcar '(lambda (row) (strcat (cadr row) ": " (il-field-text (car row)))) *il-type-fields*))
    (if (setq choice (il-choose "Change which field (Enter when done)" labels nil))
      (il-ask-field (car (nth (vl-position choice labels) *il-type-fields*)) catalog)
      (setq done T)
    )
  )
  (if cleared (il-jset defn "cleared" (il-arr cleared)) (il-jdrop defn "cleared"))
)

;; A code for a new type: SUGGESTED on Enter; upper case, ^[A-Z0-9][A-Z0-9-]{0,19}$, and not already a
;; run's, group's, other line's or another type's schedule Type.
(defun il-ask-type-code (model suggested / answer code holders block done)
  (while (not done)
    (setq answer (il-code-key (getstring (strcat "\nType code (the schedule Type, for example D1) <" suggested ">: "))))
    (setq code (if (= answer "") suggested answer) holders (il-code-holders model code))
    (cond
      ((not (il-type-code-p code)) (princ "\nA code is 1 to 20 letters, digits and dashes, starting with a letter or digit."))
      (holders (princ (strcat "\n" code " is already used by " (il-join holders " and ") "; pick another code.")))
      ((listp (setq block (tblsearch "BLOCK" (il-type-block code))))
        (if block (princ (strcat "\nThe drawing already has a block named " (il-type-block code) "; pick another code.")) (setq done T)))
      (T (setq done T))
    )
  )
  code
)

;; A code from another maker's block name, when it makes a free one.
(defun il-adopt-code (model name / index char code)
  (setq index 1 code "")
  (while (<= index (strlen name))
    (setq char (strcase (substr name index 1)) index (1+ index))
    (cond
      ((or (< 47 (ascii char) 58) (< 64 (ascii char) 91)) (setq code (strcat code char)))
      ((and (/= code "") (/= (substr code (strlen code)) "-")) (setq code (strcat code "-")))
    )
  )
  (setq code (vl-string-right-trim "-" (substr code 1 20)))
  (if (and (il-type-code-p code) (null (il-code-holders model code))) code (il-suggest-code model "F"))
)

(defun il-type-label (defn)
  (strcat (il-j defn "code") "  " (il-str (il-j defn "manufacturer_name")) " " (il-str (il-j defn "fixture_model_number")))
)

(defun il-choose-type (defs title / labels choice)
  (setq labels (mapcar 'il-type-label defs))
  (if (setq choice (il-choose title labels 1)) (nth (vl-position choice labels) defs))
)

;; A type picked by one of its fixtures, or chosen from the list; nil when there is none.
(defun il-pick-type (message / defs picked code)
  (setq defs (il-fixture-types))
  (if (null defs)
    (progn (princ "\nNo fixture types in this drawing yet: ILTYPE New, Library or Adopt.") nil)
    (progn
      (initget "List")
      (setq picked (entsel (strcat "\n" message ": pick one of its fixtures, or [List] <List>: ")))
      (if (and (listp picked) picked (= (cdr (assoc 0 (entget (car picked)))) "INSERT")
               (setq code (il-fixture-code (car picked))) (il-type-def code))
        (il-type-def code)
        (il-choose-type defs message)
      )
    )
  )
)

;; The entities selected for a symbol, or nil (saying why) when they cannot make one.
(defun il-select-symbol (/ ss index ename kind enames bad)
  (princ "\nSelect the symbol's geometry (lines, arcs, circles, polylines, text, MTEXT, hatch, points, ellipses, splines).")
  (if (setq ss (ssget))
    (progn
      (setq index 0)
      (repeat (sslength ss)
        (setq ename (ssname ss index) index (1+ index) kind (cdr (assoc 0 (entget ename))))
        (cond
          ((il-kind ename))
          ((member kind *il-symbol-kinds*) (setq enames (cons ename enames)))
          ((not (member kind bad)) (setq bad (cons kind bad)))
        )
      )
      (cond
        (bad (princ (strcat "\nThese cannot go in a fixture symbol: " (il-join (reverse bad) ", ")
                            ". Leave them out of the selection (ILTYPE Adopt makes a type from a block).")) nil)
        ((null enames) (princ "\nNothing selected can make a symbol (ilLumenate objects are left out).") nil)
        (T (reverse enames))
      )
    )
  )
)

(defun il-ask-size-rule (default / answer)
  (princ "\nSymbol: drawn at this drawing's symbol scale and resized with it (ILSETUP). Real: true size, never resized.")
  (initget "Symbol Real")
  (setq answer (getkword (strcat "\nSize [Symbol/Real] <" default ">: ")))
  (if (= (cond (answer) (T default)) "Real") "real" "symbol")
)

;; --- ILTYPE ---------------------------------------------------------------------------------------

;; New: a type from drawn geometry; the geometry becomes the block and its first fixture.
(defun il-type-new (/ enames base rule model code defn keep failed fixture)
  (if (and (setq enames (il-select-symbol)) (setq base (getpoint "\nBase point (fixtures are placed from it): ")))
    (progn
      (setq rule (il-ask-size-rule "Symbol") model (il-model))
      (setq code (il-ask-type-code model (il-suggest-code model "F")))
      (setq defn (il-obj (list (cons "code" code) (cons "size_rule" rule)
                               (cons "unit_scale" (if (= rule "real") 1.0 (float (il-symbol-scale)))))))
      (setq defn (il-ask-fields defn *il-type-ask-keys* (il-catalog) T))
      (initget "Yes No")
      (if (= (getkword "\nShow the Type code on the symbol? [Yes/No] <No>: ") "Yes") (setq defn (il-jset defn "show_tag" 'IL-TRUE)))
      (initget "Erase Keep")
      (setq keep (= (getkword "\nThe selected geometry [Erase/Keep] <Erase>: ") "Keep"))
      (setq failed (il-type-define (il-type-block code) base (mapcar '(lambda (ename) (il-copy-data (entget ename) nil)) enames) defn))
      (if failed (princ (strcat "\nAutoCAD could not copy into the symbol: " (il-join (il-unique-sorted failed) ", ") ".")))
      (if (not keep) (foreach ename enames (entdel ename)))
      (setq fixture (il-place-fixture defn base 0.0))
      (il-types-store)
      (princ (strcat "\nFixture type " code " (block " (il-type-block code) "); fixture " (il-get "id" (il-xget fixture))
                     " placed. ILTYPE Place, COPY or ARRAY places more."))
      defn
    )
  )
)

;; Place: points and rotations until Enter.
(defun il-type-place (defn / point rotation answer count)
  (setq rotation 0.0 count 0)
  (while (setq point (getpoint (strcat "\nLocation of a " (il-j defn "code") " fixture (Enter to stop): ")))
    (setq answer (getangle point (strcat "\nRotation <" (il-num->str (/ (* rotation 360.0) *il-two-pi*) 1) ">: ")))
    (if answer (setq rotation answer))
    (il-place-fixture defn point rotation)
    (setq count (1+ count))
  )
  (princ (strcat "\n" (itoa count) " " (il-j defn "code") " fixtures placed."))
  count
)

(defun il-type-edit (defn)
  (princ (strcat "\nFixture type " (il-j defn "code") ": Enter keeps an answer, - clears it."))
  (setq defn (il-type-save (il-ask-fields defn *il-type-ask-keys* (il-catalog) T)))
  (princ (strcat "\n" (il-type-label defn) " saved; its fixtures follow."))
  defn
)

;; Symbol: new geometry for the block (the definition stays); fixtures take the new symbol's scale.
(defun il-type-resymbol (defn / enames base keep failed code)
  (setq code (il-j defn "code"))
  (if (and (setq enames (il-select-symbol)) (setq base (getpoint "\nBase point of the new symbol: ")))
    (progn
      (initget "Erase Keep")
      (setq keep (= (getkword "\nThe selected geometry [Erase/Keep] <Erase>: ") "Keep"))
      (setq defn (il-jset defn "unit_scale" (if (il-type-real-p defn) 1.0 (float (il-symbol-scale)))))
      (setq failed (il-type-define (il-type-block-of code) base (mapcar '(lambda (ename) (il-copy-data (entget ename) nil)) enames) defn))
      (if failed (princ (strcat "\nAutoCAD could not copy into the symbol: " (il-join (il-unique-sorted failed) ", ") ".")))
      (if (not keep) (foreach ename enames (entdel ename)))
      (foreach ename (il-type-instances code)
        (entmod (il-scaled-insert (entget ename) (il-type-insert-scale defn)))
        (entupd ename)
      )
      (il-types-store)
      (command "_.REGEN")
      (princ (strcat "\n" code " has its new symbol."))
      defn
    )
  )
)

;; Variant: a copy of DEFN under a new code (D1-EM), its base the original, asking only what differs;
;; the fixtures ENAMES move to it.
(defun il-type-variant (defn enames / model code new failed source)
  (setq model (il-model) code (il-ask-type-code model (il-variant-code model (il-j defn "code"))))
  (setq new (il-jset (il-jset defn "code" code) "base" (il-j defn "code")))
  (foreach key '("line_key" "library" "cleared" "stamped" "symbol") (setq new (il-jdrop new key)))
  (princ (strcat "\n" code " starts as a copy of " (il-j defn "code") ": change only what differs."))
  (setq new (il-ask-changed new (il-catalog)))
  (setq source (il-type-block-of (il-j defn "code")))
  (setq failed (il-type-define (il-type-block code) (il-block-base source) (il-block-datas source nil) new))
  (foreach ename enames (il-fixture-retype ename new))
  (il-types-store)
  (princ (strcat "\nVariant " code " of " (il-j defn "code") "; " (itoa (length enames)) " fixtures moved to it."))
  new
)

;; Library: a type from the catalog's library (its symbol, or a circle and cross), stamped with the
;; library id and version, then placed.
(defun il-type-library (catalog / items labels choice item model code real defn shape datas)
  (setq items (il-items (il-j catalog "library_types")))
  (if (null items)
    (princ "\nThe catalog has no fixture type library. Add library types in the portal, then download the catalog again.")
    (progn
      (setq labels (mapcar '(lambda (entry) (strcat (il-str (il-j entry "code")) "  " (il-str (il-j entry "description")) "  ["
                                                    (il-str (il-j entry "manufacturer_name")) " " (il-str (il-j entry "fixture_model_number")) "]"))
                           items))
      (if (setq choice (il-choose "Library fixture type" labels 1))
        (progn
          (setq item (nth (vl-position choice labels) items) model (il-model) code (il-code-key (il-j item "code")))
          (setq code (il-ask-type-code model (if (and (il-type-code-p code) (null (il-code-holders model code))) code (il-suggest-code model "F"))))
          (setq real (= (il-j item "size_rule") "real"))
          (setq defn (il-obj (list (cons "code" code) (cons "size_rule" (if real "real" "symbol")) (cons "unit_scale" 1.0)
                                   (cons "library" (il-obj (list (cons "id" (il-str (il-j item "id"))) (cons "version" (il-j item "version"))))))))
          (foreach key *il-type-product-keys*
            (if (not (il-blank-p (il-j item key))) (setq defn (il-jset defn key (il-j item key))))
          )
          (setq shape (il-j item "symbol") datas (if (il-obj-p shape) (il-symbol-datas shape)))
          (il-type-define (il-type-block code) '(0.0 0.0 0.0) (if datas datas (il-default-datas real)) defn)
          (il-types-store)
          (princ (strcat "\nFixture type " code " from library " (il-str (il-j item "id")) " version " (il-str (il-j item "version")) "."))
          (il-type-place (il-type-def code))
          (il-type-def code)
        )
      )
    )
  )
)

;; Adopt: a type whose symbol is a copy of another maker's block, optionally with every insert of that
;; block made one of its fixtures.
(defun il-type-adopt (/ picked ename data source model rule code defn scale count failed)
  (setq picked (entsel "\nPick an insert of the block to make a fixture type from: "))
  (cond
    ((null picked) (princ "\nNothing picked."))
    ((/= (cdr (assoc 0 (setq data (entget (setq ename (car picked)))))) "INSERT") (princ "\nThat is not a block."))
    ((or (il-kind ename) (il-starts-with (strcase (cdr (assoc 2 data))) "IL-") (il-type-block-p (cdr (assoc 2 data))))
      (princ "\nThat is an ilLumenate symbol already; pick another manufacturer's block."))
    (T
      (setq source (cdr (assoc 2 data)) scale (abs (il-num-or-0 (cdr (assoc 41 data)))) model (il-model))
      (if (= scale 0) (setq scale 1.0))
      (setq rule (il-ask-size-rule "Real"))
      (setq code (il-ask-type-code model (il-adopt-code model source)))
      (setq defn (il-obj (list (cons "code" code) (cons "size_rule" rule)
                               (cons "unit_scale" (if (= rule "real") 1.0 (/ (float (il-symbol-scale)) scale))))))
      (setq defn (il-ask-fields defn *il-type-ask-keys* (il-catalog) T))
      (setq failed (il-type-define (il-type-block code) (il-block-base source) (il-block-datas source T) defn))
      (if failed (princ (strcat "\nAutoCAD could not copy into the symbol: " (il-join (il-unique-sorted failed) ", ") ".")))
      (initget "Yes No")
      (setq count 0)
      (if (/= (getkword (strcat "\nMake every insert of " source " a " code " fixture? [Yes/No] <Yes>: ")) "No")
        (foreach insert (il-block-inserts source) (il-convert-insert insert (il-type-def code)) (setq count (1+ count)))
      )
      (il-types-store)
      (princ (strcat "\nFixture type " code " from block " source "; " (itoa count) " inserts are now its fixtures."))
      defn
    )
  )
)

;; ((item . count) ...) in the order ITEMS first have them.
(defun il-tally (items / result pair)
  (foreach item items
    (if (setq pair (assoc item result))
      (setq result (subst (cons item (1+ (cdr pair))) pair result))
      (setq result (cons (cons item 1) result))
    )
  )
  (reverse result)
)

;; List: each type with maker, model, size rule and its fixtures by sheet and room.
(defun il-type-list (/ fixtures mine)
  (setq fixtures (il-model-fixtures))
  (if (null (il-fixture-types)) (princ "\nNo fixture types in this drawing."))
  (foreach defn (il-fixture-types)
    (setq mine (vl-remove-if-not '(lambda (fixture) (= (il-get "type" fixture) (il-j defn "code"))) fixtures))
    (princ (strcat "\n" (il-type-label defn) "  [" (if (il-type-real-p defn) "real size" "symbol")
                   (if (il-j defn "base") (strcat ", variant of " (il-j defn "base")) "")
                   (if (il-j defn "line_key") ", imported" "") "]  " (itoa (length mine)) " fixtures"))
    (foreach sheet (il-tally (mapcar 'il-item-layout mine))
      (princ (strcat "\n    " (car sheet) ": " (itoa (cdr sheet)) " ("
                     (il-join (mapcar '(lambda (room) (strcat (car room) " " (itoa (cdr room))))
                                      (il-tally (mapcar '(lambda (fixture) (if (il-blank-p (il-get "room" fixture)) "no room" (il-get "room" fixture)))
                                                        (vl-remove-if-not '(lambda (fixture) (= (il-item-layout fixture) (car sheet))) mine))))
                              ", ")
                     ")"))
    )
  )
)

;; Delete: a type with no fixtures goes; with fixtures, erase them or move them to another type first.
(defun il-type-delete (defn / code enames answer target)
  (setq code (il-j defn "code") enames (il-type-instances code))
  (cond
    ((null enames)
      (initget "Yes No")
      (if (= (getkword (strcat "\nDelete fixture type " code "? [Yes/No] <No>: ")) "Yes") (il-type-retire defn) (princ "\nNothing changed.")))
    (T
      (initget "Erase Move")
      (setq answer (getkword (strcat "\n" code " has " (itoa (length enames)) " fixtures. [Erase/Move to another type] <keep the type>: ")))
      (cond
        ((= answer "Erase") (foreach ename enames (entdel ename)) (il-type-retire defn))
        ((and (= answer "Move")
              (setq target (il-choose-type (vl-remove-if '(lambda (other) (= (il-j other "code") code)) (il-fixture-types)) "Move them to")))
          (foreach ename enames (il-fixture-retype ename target))
          (il-type-retire defn))
        ((= answer "Move") (princ "\nThere is no other type to move them to; nothing changed."))
        (T (princ "\nNothing changed."))
      )
    )
  )
)

(defun c:ILTYPE (/ action defn default)
  (il-begin)
  (il-assets-ensure)
  (il-update-fixtures nil)
  (setq default (if (il-fixture-types) "Place" "New"))
  (initget "New Place Edit Symbol Variant Library Adopt List Delete")
  (setq action (getkword (strcat "\nFixture type [New/Place/Edit/Symbol/Variant/Library/Adopt/List/Delete] <" default ">: ")))
  (if (null action) (setq action default))
  (cond
    ((= action "New") (il-type-new))
    ((= action "Library") (il-type-library (il-require-catalog)))
    ((= action "Adopt") (il-type-adopt))
    ((= action "List") (il-type-list))
    ((setq defn (il-pick-type (strcat action " which fixture type")))
      (cond
        ((= action "Place") (il-type-place defn))
        ((= action "Edit") (il-type-edit defn))
        ((= action "Symbol") (il-type-resymbol defn))
        ((= action "Delete") (il-type-delete defn))
        ((= action "Variant")
          (princ (strcat "\nSelect the " (il-j defn "code") " fixtures that become the variant (Enter for none)."))
          (il-type-variant defn (il-select-fixtures (il-j defn "code"))))
      )
    )
  )
  (il-end)
)

;; --- ILAMEND --------------------------------------------------------------------------------------

;; Placement details for every fixture in ENAMES: Enter keeps each fixture's own, "-" clears.
(defun il-amend-placement (enames / changes values shown answer size)
  (foreach row *il-fixture-details*
    (setq values (il-unique-sorted (mapcar '(lambda (ename) (il-str (il-get (car row) (il-xget ename)))) enames)) size (cadr row))
    (setq shown (cond ((cdr values) "each keeps its own") ((= (car values) "") "none") (T (car values))))
    (setq answer (il-trim (getstring T (strcat "\n" (cadr (assoc (car row) *il-detail-labels*)) " <" shown ">, - clears: "))))
    (cond
      ((= answer ""))
      ((= answer "-") (setq changes (append changes (list (list (car row))))))
      (T
        (if (> (strlen answer) size)
          (progn (princ (strcat "\nKept the first " (itoa size) " characters.")) (setq answer (substr answer 1 size)))
        )
        (setq changes (append changes (list (cons (car row) answer))))
      )
    )
  )
  (if changes (foreach ename enames (il-xupdate ename changes)))
  (princ (strcat "\n" (itoa (length enames)) " fixtures " (if changes "updated." "unchanged.")))
)

(defun c:ILAMEND (/ implied enames answer defn action codes)
  (setq implied (ssget "_I" (list '(0 . "INSERT") (cons 2 (strcat *il-type-prefix* "*")))))
  (il-begin)
  (il-assets-ensure)
  (il-update-fixtures nil)
  (setq enames (il-fixtures-of implied nil))
  (if (null enames)
    (progn
      (initget "Select Type")
      (setq answer (getkword "\nFixtures to amend (Type: every fixture of one type) [Select/Type] <Select>: "))
      (if (= answer "Type")
        (if (setq defn (il-pick-type "Every fixture of which type")) (setq enames (il-type-instances (il-j defn "code"))))
        (progn (princ "\nSelect the fixtures (a window, or QSELECT before ILAMEND).") (setq enames (il-select-fixtures nil)))
      )
    )
  )
  (if (null enames)
    (princ "\nNo ilLumenate fixtures selected.")
    (progn
      (initget "Placement Variant Type Clear")
      (setq action (getkword (strcat "\n" (itoa (length enames)) " fixtures. [Placement/Variant/Type/Clear] <Placement>: ")))
      (cond
        ((= action "Clear")
          (foreach ename enames (il-xupdate ename (mapcar '(lambda (row) (list (car row))) *il-fixture-details*)))
          (princ (strcat "\nPlacement details cleared on " (itoa (length enames)) " fixtures.")))
        ((= action "Type")
          (if (setq defn (il-choose-type (il-fixture-types) "Move the fixtures to type"))
            (progn
              (foreach ename enames (il-fixture-retype ename defn))
              (princ (strcat "\n" (itoa (length enames)) " fixtures are now " (il-j defn "code") ".")))))
        ((= action "Variant")
          (setq codes (il-unique-sorted (mapcar 'il-str (mapcar 'il-fixture-code enames))))
          (cond
            ((cdr codes) (princ (strcat "\nThose fixtures are of types " (il-join codes ", ") "; a variant is made from one type.")))
            ((null (setq defn (il-type-def (car codes)))) (princ "\nThe drawing does not define those fixtures' type."))
            (T (il-type-variant defn enames))
          ))
        (T (il-amend-placement enames))
      )
    )
  )
  (il-end)
)
