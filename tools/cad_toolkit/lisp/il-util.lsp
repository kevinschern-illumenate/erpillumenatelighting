;;; il-util.lsp -- ilLumenate CAD toolkit: pure helpers (strings, lists, numbers).
;;;
;;; No AutoCAD calls here, so tools/cad_toolkit/test/mini_lisp.py can run it in CI. Plain AutoLISP
;;; plus a few vl- string and list functions that full AutoCAD, LT 2024+ and Mac all provide
;;; (no vlax-/vla- ActiveX, no reactors).

(setq *il-version* "0.14.0")

;; --- Association lists ------------------------------------------------------------------------

(defun il-get (key alist / pair)
  (if (setq pair (assoc key alist)) (cdr pair))
)

(defun il-put (key value alist)
  (if (assoc key alist)
    (subst (cons key value) (assoc key alist) alist)
    (append alist (list (cons key value)))
  )
)

(defun il-drop (key alist / result)
  (foreach pair alist
    (if (not (equal (car pair) key)) (setq result (cons pair result)))
  )
  (reverse result)
)

;; --- Strings ----------------------------------------------------------------------------------

(defun il-str (value)
  (cond
    ((null value) "")
    ((= (type value) 'STR) value)
    ((= (type value) 'INT) (itoa value))
    ((= (type value) 'REAL) (il-num->str value 4))
    (T (vl-princ-to-string value))
  )
)

(defun il-trim (text)
  (vl-string-trim " \t\r\n" (il-str text))
)

(defun il-split (text sep / parts at size)
  (setq size (strlen sep))
  (while (setq at (vl-string-search sep text))
    (setq parts (cons (substr text 1 at) parts)
          text (substr text (+ at size 1)))
  )
  (reverse (cons text parts))
)

(defun il-join (items sep / result)
  (setq result "")
  (foreach item items
    (setq result (if (= result "") (il-str item) (strcat result sep (il-str item))))
  )
  result
)

(defun il-replace-all (text old new / at result size)
  (setq result "" size (strlen old))
  (while (setq at (vl-string-search old text))
    (setq result (strcat result (substr text 1 at) new)
          text (substr text (+ at size 1)))
  )
  (strcat result text)
)

(defun il-starts-with (text prefix)
  (and (>= (strlen text) (strlen prefix)) (= (substr text 1 (strlen prefix)) prefix))
)

;; SLUG made unique among USED ids of at most SIZE characters: "COVE", then "COVE-2", "COVE-3" (the slug
;; is cut so the suffix fits).
(defun il-unique-id (slug used size / number suffix candidate)
  (setq candidate slug number 1)
  (while (member candidate used)
    (setq number (1+ number) suffix (strcat "-" (itoa number))
          candidate (strcat (vl-string-right-trim "._-" (substr slug 1 (- size (strlen suffix)))) suffix))
  )
  candidate
)

(defun il-pad2 (number)
  (if (< number 10) (strcat "0" (itoa number)) (itoa number))
)

;; --- Numbers ----------------------------------------------------------------------------------

(defun il-floor (x / n)
  (setq n (fix x))
  (if (and (< x 0) (/= x n)) (1- n) n)
)

;; The first N items of ITEMS.
(defun il-first-n (items n / result)
  (while (and items (> n 0))
    (setq result (cons (car items) result) items (cdr items) n (1- n))
  )
  (reverse result)
)

(defun il-ceil (x / n)
  (setq n (fix x))
  (if (and (> x 0) (/= x n)) (1+ n) n)
)

;; Round half away from zero to DIGITS decimals (display values).
(defun il-round (x digits / scale)
  (setq scale (expt 10.0 digits))
  (if (minusp x)
    (- (/ (il-floor (+ (* (- x) scale) 0.5)) scale))
    (/ (il-floor (+ (* x scale) 0.5)) scale)
  )
)

;; Round half to even to a whole number, like Python's round(): the configurator's equal split
;; (tape_neon_configurator._compute_run_split) uses it, so the hint must too.
(defun il-round-even (x / low diff)
  (setq low (il-floor x) diff (- x low))
  (cond
    ((< diff 0.5) low)
    ((> diff 0.5) (1+ low))
    ((= (rem low 2) 0) low)
    (T (1+ low))
  )
)

;; Python round(x, digits) for reporting (half to even on the scaled value, then back).
(defun il-round-py (x digits / scale scaled low diff)
  (setq scale (expt 10.0 digits) scaled (* x scale) low (il-floor scaled) diff (- scaled low))
  (cond
    ((< (abs (- diff 0.5)) 1e-9) (/ (il-round-even scaled) scale))
    (T (/ (il-floor (+ scaled 0.5)) scale))
  )
)

;; A number as text with at most DIGITS decimals and no trailing zeros ("12", "12.5").
(defun il-num->str (x digits / text)
  (if (= (type x) 'INT)
    (itoa x)
    (progn
      (setq text (rtos (il-round x digits) 2 digits))
      (if (vl-string-search "." text)
        (progn
          (setq text (vl-string-right-trim "0" text))
          (if (= (substr text (strlen text)) ".") (setq text (substr text 1 (1- (strlen text)))))
        )
      )
      (if (= text "-0") "0" text)
    )
  )
)

;; TEXT as a number when it is a plain decimal ("24", "4.4", ".5", "1.97"), else nil.
(defun il-parse-number (text / index char digits dots)
  (setq text (il-trim text) index 1 digits 0 dots 0)
  (while (<= index (strlen text))
    (setq char (substr text index 1) index (1+ index))
    (cond
      ((< 47 (ascii char) 58) (setq digits (1+ digits)))
      ((= char ".") (setq dots (1+ dots)))
      (T (setq dots 2))
    )
  )
  (if (and (> digits 0) (< dots 2)) (atof text))
)

(defun il-number (value)
  (cond
    ((numberp value) value)
    ((and (= (type value) 'STR) (/= (il-trim value) "")) (atof value))
    (T nil)
  )
)

;; A dotted version as integers: "0.10.2" -> (0 10 2). Text after a part's digits is ignored.
(defun il-version-parts (text)
  (mapcar 'atoi (il-split (il-trim text) "."))
)

;; True when version A is older than version B, comparing each dotted part as a number ("0.9" < "0.10";
;; missing parts count as 0, so "0.5" equals "0.5.0").
(defun il-version< (a b / pa pb x y result done)
  (setq pa (il-version-parts a) pb (il-version-parts b))
  (while (and (not done) (or pa pb))
    (setq x (if pa (car pa) 0) y (if pb (car pb) 0) pa (cdr pa) pb (cdr pb))
    (cond
      ((< x y) (setq result T done T))
      ((> x y) (setq done T))
    )
  )
  result
)

(defun il-sum (numbers / total)
  (setq total 0.0)
  (foreach n numbers (if (numberp n) (setq total (+ total n))))
  total
)

;; --- Copies and scaling -----------------------------------------------------------------------

;; True when handle A was made before handle B (handles are hex and only grow).
(defun il-handle< (a b)
  (if (= (strlen a) (strlen b)) (< (strcase a) (strcase b)) (< (strlen a) (strlen b)))
)

;; Which tagged entities are copies. COPY and paste duplicate XData, so a copy carries the original's
;; id and the handle the original stored as "self". RECORDS: ((key id self handle) ...). Among the
;; entities sharing an id, the oldest one still on its own handle keeps it (the oldest of them all
;; when none is); the rest are copies. Returns ((copy-key . keeper-handle) ...).
(defun il-copies (records / groups group candidates keeper result)
  (foreach record records
    (if (/= (il-str (cadr record)) "")
      (setq groups (il-put (cadr record) (append (il-get (cadr record) groups) (list record)) groups))
    )
  )
  (foreach pair groups
    (setq group (cdr pair))
    (if (cdr group)
      (progn
        (setq candidates (vl-remove-if-not '(lambda (record) (= (nth 2 record) (nth 3 record))) group) keeper nil)
        (foreach record (if candidates candidates group)
          (if (or (null keeper) (il-handle< (nth 3 record) (nth 3 keeper))) (setq keeper record))
        )
        (foreach record group
          (if (not (equal (car record) (car keeper))) (setq result (cons (cons (car record) (nth 3 keeper)) result)))
        )
      )
    )
  )
  (reverse result)
)

;; The part of an id before its trailing number: "L1-03" -> "L1-", "CAB-2" -> "CAB-", "kitchen" -> "kitchen-".
(defun il-id-prefix (id / end)
  (setq end (strlen id))
  (while (and (> end 0) (< 47 (ascii (substr id end 1)) 58)) (setq end (1- end)))
  (if (= end (strlen id)) (strcat id "-") (substr id 1 end))
)

;; Natural order of ids: "N2-9" before "N2-10" (same prefix, numeric tail), else plain text order.
(defun il-id-less (a b / pa pb)
  (setq pa (il-id-parts a) pb (il-id-parts b))
  (if (and (= (car pa) (car pb)) (cdr pa) (cdr pb)) (< (cdr pa) (cdr pb)) (< a b))
)

;; ("N2-" . 10) for "N2-10"; (text . nil) without a numeric tail.
(defun il-id-parts (text / index)
  (setq text (il-str text) index (strlen text))
  (while (and (> index 0) (<= 48 (ascii (substr text index 1)) 57)) (setq index (1- index)))
  (if (< index (strlen text)) (cons (substr text 1 index) (atoi (substr text (1+ index)))) (cons text nil))
)

;; POINT scaled by FACTOR about BASE.
(defun il-scale-about (base point factor)
  (mapcar '(lambda (b p) (+ b (* factor (- p b)))) base point)
)

;; Where an attribute of a block item ("ATTDEF" tag x y ...) lands for an insert at BASE, SCALE, ROTATION.
(defun il-attdef-point (base scale rotation item / x y)
  (setq x (* scale (nth 2 item)) y (* scale (nth 3 item)))
  (list (+ (car base) (- (* x (cos rotation)) (* y (sin rotation))))
        (+ (cadr base) (* x (sin rotation)) (* y (cos rotation)))
        (if (caddr base) (caddr base) 0.0))
)

;; DATA (an entity list) with group CODE set to VALUE, added when missing.
(defun il-set-group (code value data)
  (if (assoc code data)
    (subst (cons code value) (assoc code data) data)
    (append data (list (cons code value)))
  )
)

;; The text alignment groups for a block item: centred ones carry ((72 . 1) (74 . 0) (11 . point)).
(defun il-align-groups (item point)
  (if (= (nth 8 item) "center") (list '(72 . 1) '(74 . 0) (cons 11 point)) '((72 . 0)))
)
