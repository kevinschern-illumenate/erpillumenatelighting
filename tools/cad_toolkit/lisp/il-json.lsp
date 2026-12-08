;;; il-json.lsp -- ilLumenate CAD toolkit: a small JSON reader and writer (no network, no ActiveX).
;;;
;;; Values: an object is (IL-OBJ (key . value) ...), an array (IL-ARR item ...), true IL-TRUE,
;;; false IL-FALSE, null nil; strings and numbers are themselves. The reader takes a file (line by
;;; line, so a large catalog never becomes one huge string) or a string. Pure: CI runs it.

;; --- Constructors and accessors ----------------------------------------------------------------

(defun il-obj (pairs) (cons 'IL-OBJ pairs))
(defun il-arr (items) (cons 'IL-ARR items))
(defun il-obj-p (value) (and (listp value) value (eq (car value) 'IL-OBJ)))
(defun il-arr-p (value) (and (listp value) value (eq (car value) 'IL-ARR)))
(defun il-true-p (value) (eq value 'IL-TRUE))
(defun il-bool (flag) (if flag 'IL-TRUE 'IL-FALSE))

;; The value at KEY of an object (nil when absent or null).
(defun il-j (obj key)
  (if (il-obj-p obj) (il-get key (cdr obj)))
)

;; The value at a key path: (il-jp catalog '("settings" "stale_days")).
(defun il-jp (value path)
  (foreach key path (setq value (il-j value key)))
  value
)

;; The items of an array (nil for anything else).
(defun il-items (value)
  (if (il-arr-p value) (cdr value))
)

(defun il-keys (obj)
  (if (il-obj-p obj) (mapcar 'car (cdr obj)))
)

(defun il-jset (obj key value)
  (il-obj (il-put key value (cdr obj)))
)

;; --- Reader -----------------------------------------------------------------------------------
;; State: *il-jr-text* is the current chunk, *il-jr-pos* the 1-based position in it, *il-jr-file*
;; the open file (or nil when reading a string).

(defun il-jr-more ()
  (if (and *il-jr-file* (> *il-jr-pos* (strlen *il-jr-text*)))
    (progn
      (setq *il-jr-text* (read-line *il-jr-file*) *il-jr-pos* 1)
      (if *il-jr-text* (setq *il-jr-text* (strcat *il-jr-text* "\n")) (setq *il-jr-text* "" *il-jr-file* nil))
    )
  )
  (<= *il-jr-pos* (strlen *il-jr-text*))
)

(defun il-jr-peek ()
  (if (il-jr-more) (substr *il-jr-text* *il-jr-pos* 1))
)

(defun il-jr-next (/ char)
  (if (setq char (il-jr-peek)) (setq *il-jr-pos* (1+ *il-jr-pos*)))
  char
)

(defun il-jr-space (/ char)
  (while (and (setq char (il-jr-peek)) (member char '(" " "\t" "\n" "\r")))
    (setq *il-jr-pos* (1+ *il-jr-pos*))
  )
)

(defun il-jr-fail (message)
  (setq *il-jr-error* message)
  (exit)
)

(defun il-jr-expect (word / index)
  (setq index 1)
  (while (<= index (strlen word))
    (if (/= (il-jr-next) (substr word index 1)) (il-jr-fail (strcat "JSON: expected " word)))
    (setq index (1+ index))
  )
)

;; Windows-1252 bytes 128-159 and the Unicode characters they stand for. AutoCAD before 2021 reads and
;; writes text in the system code page (one byte a character); 2021 and later give Unicode codes.
(setq *il-cp1252*
  '((128 . 8364) (130 . 8218) (131 . 402) (132 . 8222) (133 . 8230) (134 . 8224) (135 . 8225) (136 . 710)
    (137 . 8240) (138 . 352) (139 . 8249) (140 . 338) (142 . 381) (145 . 8216) (146 . 8217) (147 . 8220)
    (148 . 8221) (149 . 8226) (150 . 8211) (151 . 8212) (152 . 732) (153 . 8482) (154 . 353) (155 . 8250)
    (156 . 339) (158 . 382) (159 . 376)))

;; The character for Unicode CODE in this AutoCAD: itself where chr takes it (2021 and later, or Latin-1
;; on any version), else its Windows-1252 byte; nil when neither has it.
(defun il-jr-native (code / result byte)
  (setq result (vl-catch-all-apply 'chr (list code)))
  (cond
    ((and (not (vl-catch-all-error-p result)) (= (type result) 'STR) (= (strlen result) 1) (= (ascii result) code)) result)
    ((setq byte (car (vl-some '(lambda (pair) (if (= (cdr pair) code) (list (car pair)))) *il-cp1252*))) (chr byte))
  )
)

(defun il-jr-hex (text / value index char code)
  (setq value 0 index 1)
  (while (<= index (strlen text))
    (setq char (strcase (substr text index 1)) code (ascii char))
    (setq value (+ (* value 16) (if (>= code 65) (- code 55) (- code 48))))
    (setq index (1+ index))
  )
  value
)

(defun il-jr-string (/ parts char escape code done)
  (il-jr-next) ; opening quote
  (while (not done)
    (setq char (il-jr-next))
    (cond
      ((null char) (il-jr-fail "JSON: unterminated string"))
      ((= char "\"") (setq done T))
      ((= char "\\")
        (setq escape (il-jr-next))
        (setq parts
          (cons
            (cond
              ((= escape "n") "\n")
              ((= escape "t") "\t")
              ((= escape "r") "\r")
              ((= escape "b") "")
              ((= escape "f") "")
              ((= escape "u")
                (setq code (il-jr-hex (strcat (il-jr-next) (il-jr-next) (il-jr-next) (il-jr-next))))
                (cond ((and (> code 31) (< code 127)) (chr code)) ((> code 159) (cond ((il-jr-native code)) (T "?"))) (T "?"))
              )
              (T escape)
            )
            parts
          )
        )
      )
      (T (setq parts (cons char parts)))
    )
  )
  (apply 'strcat (reverse parts))
)

(defun il-jr-number (/ text char real)
  (setq text "")
  (while (and (setq char (il-jr-peek)) (vl-string-search char "+-0123456789.eE"))
    (if (vl-string-search char ".eE") (setq real T))
    (setq text (strcat text char) *il-jr-pos* (1+ *il-jr-pos*))
  )
  (if (or real (> (strlen text) 9)) (atof text) (atoi text))
)

(defun il-jr-value (/ char items pairs key)
  (il-jr-space)
  (setq char (il-jr-peek))
  (cond
    ((null char) (il-jr-fail "JSON: unexpected end"))
    ((= char "{")
      (il-jr-next)
      (il-jr-space)
      (if (= (il-jr-peek) "}")
        (il-jr-next)
        (progn
          (setq char ",")
          (while (= char ",")
            (il-jr-space)
            (setq key (il-jr-string))
            (il-jr-space)
            (if (/= (il-jr-next) ":") (il-jr-fail "JSON: expected :"))
            (setq pairs (cons (cons key (il-jr-value)) pairs))
            (il-jr-space)
            (setq char (il-jr-next))
          )
          (if (/= char "}") (il-jr-fail "JSON: expected }"))
        )
      )
      (il-obj (reverse pairs))
    )
    ((= char "[")
      (il-jr-next)
      (il-jr-space)
      (if (= (il-jr-peek) "]")
        (il-jr-next)
        (progn
          (setq char ",")
          (while (= char ",")
            (setq items (cons (il-jr-value) items))
            (il-jr-space)
            (setq char (il-jr-next))
          )
          (if (/= char "]") (il-jr-fail "JSON: expected ]"))
        )
      )
      (il-arr (reverse items))
    )
    ((= char "\"") (il-jr-string))
    ((= char "t") (il-jr-expect "true") 'IL-TRUE)
    ((= char "f") (il-jr-expect "false") 'IL-FALSE)
    ((= char "n") (il-jr-expect "null") nil)
    (T (il-jr-number))
  )
)

;; Parse TEXT; returns the value, or nil with *il-jr-error* set.
(defun il-json-parse (text / result)
  (setq *il-jr-text* text *il-jr-pos* 1 *il-jr-file* nil *il-jr-error* nil)
  (setq result (vl-catch-all-apply 'il-jr-value nil))
  (if (vl-catch-all-error-p result)
    (progn (if (null *il-jr-error*) (setq *il-jr-error* (vl-catch-all-error-message result))) nil)
    result
  )
)

;; Parse the JSON file at PATH; returns the value, or nil with *il-jr-error* set.
(defun il-json-read-file (path / file result)
  (setq *il-jr-error* nil)
  (if (not (setq file (open path "r")))
    (progn (setq *il-jr-error* (strcat "Cannot open " path)) nil)
    (progn
      (setq *il-jr-text* "" *il-jr-pos* 1 *il-jr-file* file)
      (setq result (vl-catch-all-apply 'il-jr-value nil))
      (close file)
      (setq *il-jr-file* nil)
      (if (vl-catch-all-error-p result)
        (progn (if (null *il-jr-error*) (setq *il-jr-error* (vl-catch-all-error-message result))) nil)
        result
      )
    )
  )
)

;; --- Writer -----------------------------------------------------------------------------------

;; Four lower-case hex digits of VALUE (0 to 65535).
(defun il-jw-hex4 (value / digits out)
  (setq digits "0123456789abcdef" out "")
  (repeat 4 (setq out (strcat (substr digits (1+ (rem value 16)) 1) out) value (/ value 16)))
  out
)

;; The Unicode code of character CODE as this AutoCAD gives it (a Windows-1252 byte before 2021), or nil.
(defun il-jw-unicode (code)
  (cond
    ((cdr (assoc code *il-cp1252*)))
    ((< code 160) nil)
    ((> code 65535) nil)
    (T code)
  )
)

;; A JSON string in plain ASCII: any other character is written as a \u escape. AutoCAD writes files in
;; the system code page, so a raw degree sign would be byte 0xB0, which is not UTF-8 (portal uploads
;; before 0.10.1 failed with "The file could not be read").
(defun il-jw-string (text / index char code out)
  (setq index 1 out (list "\""))
  (while (<= index (strlen text))
    (setq char (substr text index 1) code (ascii char))
    (setq out
      (cons
        (cond
          ((= char "\"") "\\\"")
          ((= char "\\") "\\\\")
          ((= code 10) "\\n")
          ((= code 13) "\\r")
          ((= code 9) "\\t")
          ((< code 32) " ")
          ((= code 127) " ")
          ((> code 127) (if (setq code (il-jw-unicode code)) (strcat "\\u" (il-jw-hex4 code)) "?"))
          (T char)
        )
        out
      )
    )
    (setq index (1+ index))
  )
  (apply 'strcat (reverse (cons "\"" out)))
)

;; The JSON text pieces of VALUE, appended in reverse to ACC (callers reverse once).
(defun il-jw-pieces (value acc / first)
  (cond
    ((null value) (cons "null" acc))
    ((eq value 'IL-TRUE) (cons "true" acc))
    ((eq value 'IL-FALSE) (cons "false" acc))
    ((= (type value) 'STR) (cons (il-jw-string value) acc))
    ((= (type value) 'INT) (cons (itoa value) acc))
    ((= (type value) 'REAL) (cons (il-num->str value 6) acc))
    ((il-obj-p value)
      (setq acc (cons "{" acc) first T)
      (foreach pair (cdr value)
        (if (not first) (setq acc (cons "," acc)))
        (setq first nil acc (cons ":" (cons (il-jw-string (car pair)) acc)))
        (setq acc (il-jw-pieces (cdr pair) acc))
      )
      (cons "}" acc)
    )
    ((il-arr-p value)
      (setq acc (cons "[" acc) first T)
      (foreach item (cdr value)
        (if (not first) (setq acc (cons "," acc)))
        (setq first nil acc (il-jw-pieces item acc))
      )
      (cons "]" acc)
    )
    (T (cons (il-jw-string (il-str value)) acc))
  )
)

(defun il-json-text (value)
  (apply 'strcat (reverse (il-jw-pieces value nil)))
)

;; Write VALUE to PATH, a few hundred characters per line so no line is ever too long to read back.
(defun il-json-write-file (value path / file line piece)
  (if (setq file (open path "w"))
    (progn
      (setq line "")
      (foreach piece (reverse (il-jw-pieces value nil))
        (setq line (strcat line piece))
        (if (and (> (strlen line) 200) (member (substr line (strlen line)) '("," "{" "[")))
          (progn (write-line line file) (setq line ""))
        )
      )
      (if (/= line "") (write-line line file))
      (close file)
      T
    )
  )
)
