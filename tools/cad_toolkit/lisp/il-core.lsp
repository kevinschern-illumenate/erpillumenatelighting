;;; il-core.lsp -- ilLumenate CAD toolkit: command wrapper, XData and drawing storage (plan 3.1).
;;;
;;; Every command runs inside il-begin / il-end: one undo step, system variables restored, and an
;;; *error* handler that puts both back if the user cancels. Entities carry XData under the app
;;; "ILLUMENATE" as key/value strings with a schema version; long data (styles, settings, other
;;; lines, overrides) lives in XRECORDs of the "ILLUMENATE" dictionary in the named object dictionary.
;;; Only entget/entmod/entmake and dictionary functions: works on full AutoCAD, LT 2024+ and Mac.

(setq *il-app* "ILLUMENATE" *il-dict* "ILLUMENATE" *il-xdata-schema* 1)
(setq *il-sysvars* '("CMDECHO" "OSMODE" "CLAYER" "ATTREQ" "ATTDIA" "DIMZIN"))

;; --- Command wrapper ----------------------------------------------------------------------------

(defun il-begin (/ saved)
  (setq *il-json-cache* nil *il-layout* nil *il-tag-index* nil *il-types-cache* nil *il-fixture-ids* nil)
  (setq *il-saved-vars* (mapcar '(lambda (name) (cons name (getvar name))) *il-sysvars*))
  (setq *il-old-error* *error*)
  (setq *error* il-error)
  (setvar "CMDECHO" 0)
  (setvar "ATTREQ" 0)
  (setvar "DIMZIN" 8)
  (command "_.UNDO" "_BEGIN")
  T
)

(defun il-restore ()
  (foreach pair *il-saved-vars*
    (if (cdr pair) (vl-catch-all-apply 'setvar (list (car pair) (cdr pair))))
  )
)

(defun il-end ()
  (command "_.UNDO" "_END")
  (il-restore)
  (setq *error* *il-old-error*)
  (princ)
)

(defun il-error (message)
  (while (> (getvar "CMDACTIVE") 0) (command))
  (command "_.UNDO" "_END")
  (il-restore)
  (setq *error* *il-old-error*)
  (if (not (member message '("Function cancelled" "quit / exit abort" "console break")))
    (princ (strcat "\nilLumenate: " message))
  )
  (princ)
)

;; Capability report for the Phase 0 spike and ILVERSION: what this AutoCAD offers.
(defun il-capabilities ()
  (list
    (cons "product" (getvar "PRODUCT"))
    (cons "version" (getvar "ACADVER"))
    (cons "platform" (getvar "PLATFORM"))
    (cons "activex" (if (= (type vlax-get-acad-object) 'SUBR) "yes" "no"))
    (cons "reactors" (if (= (type vlr-object-reactor) 'SUBR) "yes" "no"))
    (cons "dcl" (if (= (type load_dialog) 'SUBR) "yes" "no"))
  )
)

(defun il-platform ()
  (strcat (getvar "PRODUCT") " " (substr (getvar "ACADVER") 1 4))
)

;; --- XData ------------------------------------------------------------------------------------

;; The ILLUMENATE XData of ENAME as ((key . value) ...), migrated to the current schema.
(defun il-xget (ename / data items result key)
  (setq data (cdr (assoc -3 (entget ename (list *il-app*)))))
  (setq items (cdr (assoc *il-app* data)))
  (while items
    (if (= (car (car items)) 1000)
      (progn
        (setq key (cdr (car items)) items (cdr items))
        (setq result (cons (cons key (if items (cdr (car items)) "")) result))
      )
    )
    (setq items (cdr items))
  )
  (il-xmigrate (reverse result))
)

;; Schema migrations: each step lifts XData written by an older toolkit. Version 1 is the first.
(defun il-xmigrate (pairs / version)
  (setq version (atoi (il-str (il-get "sv" pairs))))
  (cond
    ((null pairs) nil)
    ((< version 1) (il-put "sv" "1" pairs))
    (T pairs)
  )
)

;; Replace ENAME's ILLUMENATE XData with PAIRS ((key . value) ...); values become text <= 250 chars.
(defun il-xset (ename pairs / data entity)
  (regapp *il-app*)
  (setq pairs (il-put "sv" (itoa *il-xdata-schema*) pairs))
  (foreach pair pairs
    (if (and (cdr pair) (/= (il-str (cdr pair)) ""))
      (setq data (append data (list (cons 1000 (car pair)) (cons 1000 (substr (il-str (cdr pair)) 1 250)))))
    )
  )
  (setq entity (vl-remove-if '(lambda (item) (= (car item) -3)) (entget ename)))
  (entmod (append entity (list (list -3 (cons *il-app* data)))))
  (entupd ename)
)

(defun il-xupdate (ename changes / pairs)
  (setq pairs (il-xget ename))
  (foreach change changes (setq pairs (il-put (car change) (cdr change) pairs)))
  (il-xset ename pairs)
)

(defun il-kind (ename) (il-get "kind" (il-xget ename)))

;; Every entity with ILLUMENATE XData of KIND ("RUN", "ROOM", "CABINET", "PSU", "WIRE").
(defun il-entities (kind / ss index result ename)
  (if (setq ss (ssget "_X" (list (list -3 (list *il-app*)))))
    (progn
      (setq index 0)
      (repeat (sslength ss)
        (setq ename (ssname ss index) index (1+ index))
        (if (= (il-kind ename) kind) (setq result (cons ename result)))
      )
    )
  )
  (reverse result)
)

(defun il-handle (ename) (cdr (assoc 5 (entget ename))))

(defun il-find-id (kind id / found)
  (foreach ename (il-entities kind)
    (if (= (il-get "id" (il-xget ename)) id) (setq found ename))
  )
  found
)

;; The next free tag: (il-next-id "RUN" "L1-") returns "L1-03".
(defun il-next-id (kind prefix / used number)
  (foreach ename (il-entities kind)
    (setq used (cons (il-get "id" (il-xget ename)) used))
  )
  (setq number 1)
  (while (member (strcat prefix (il-pad2 number)) used) (setq number (1+ number)))
  (strcat prefix (il-pad2 number))
)

;; --- Drawing storage (named object dictionary) ------------------------------------------------

(defun il-dict (/ found)
  (if (setq found (dictsearch (namedobjdict) *il-dict*))
    (cdr (assoc -1 found))
    (dictadd (namedobjdict) *il-dict* (entmakex '((0 . "DICTIONARY") (100 . "AcDbDictionary"))))
  )
)

;; Store TEXT under KEY, in 250-character chunks.
(defun il-store (key text / dict chunks index)
  (setq dict (il-dict) index 1)
  (while (<= index (strlen text))
    (setq chunks (cons (cons 1 (substr text index 250)) chunks) index (+ index 250))
  )
  (if (dictsearch dict key) (entdel (cdr (assoc -1 (dictsearch dict key)))))
  (dictremove dict key)
  (dictadd dict key
    (entmakex (append '((0 . "XRECORD") (100 . "AcDbXrecord")) (reverse chunks) (if (null chunks) '((1 . "")))))
  )
  text
)

(defun il-fetch (key / record)
  (if (setq record (dictsearch (il-dict) key))
    (apply 'strcat (mapcar 'cdr (vl-remove-if-not '(lambda (item) (= (car item) 1)) record)))
  )
)

;; JSON values in the dictionary.
(defun il-store-json (key value)
  (il-store key (il-json-text value))
  (setq *il-json-cache* (cons (cons key value) (vl-remove-if '(lambda (pair) (= (car pair) key)) *il-json-cache*)))
  value
)
;; Parsed values are kept for the rest of the command (settings and styles are read per run).
(defun il-fetch-json (key / text cached value)
  (if (setq cached (assoc key *il-json-cache*))
    (cdr cached)
    (progn
      (setq value (if (and (setq text (il-fetch key)) (/= text "")) (il-json-parse text)))
      (setq *il-json-cache* (cons (cons key value) *il-json-cache*))
      value
    )
  )
)

;; Drawing settings: an object of schedule, project, catalog path and hash, revision, scale flag.
(defun il-settings () (if (il-fetch-json "SETTINGS") (il-fetch-json "SETTINGS") (il-obj nil)))
(defun il-setting (key) (il-j (il-settings) key))
(defun il-set-setting (key value) (il-store-json "SETTINGS" (il-jset (il-settings) key value)))

;; --- Prompts ----------------------------------------------------------------------------------

;; Pick one of ITEMS (strings) by number; DEFAULT-INDEX is 1-based. Returns the item or nil.
;; A number outside the list asks again; Enter takes the default (nil when there is none).
(defun il-choose (title items default-index / index answer done)
  (if (and default-index (or (< default-index 1) (> default-index (length items)))) (setq default-index 1))
  (if items
    (progn
      (princ (strcat "\n" title ":"))
      (setq index 1)
      (foreach item items
        (princ (strcat "\n  " (itoa index) ". " (il-str item)))
        (setq index (1+ index))
      )
      (while (not done)
        (initget 4)
        (setq answer (getint (strcat "\nNumber" (if default-index (strcat " <" (itoa default-index) ">") "") ": ")))
        (if (null answer) (setq answer default-index))
        (if (or (null answer) (and (> answer 0) (<= answer (length items))))
          (setq done T)
          (princ (strcat "\nPick 1 to " (itoa (length items)) "."))
        )
      )
      (if answer (nth (1- answer) items))
    )
  )
)

;; An id for a new KIND entity: the typed one when it is free, else the next free one after PREFIX.
;; The typed tag is cleaned to a valid CAD id first (il-id-clean, 0.13.2), saying what it became: the
;; ilq/2 package refuses a space or any character but letters, digits, ".", "_" and "-", so "CAB 1" is
;; CAB-1.
(defun il-ask-id (kind message prefix / suggested typed id)
  (setq suggested (il-next-id kind prefix) typed (il-trim (il-ask message suggested)) id (il-id-clean typed))
  (if (and (/= id "") (/= id typed))
    (princ (strcat "\nA tag is letters, digits, \".\", \"_\" and \"-\": " typed " is " id "."))
  )
  (cond
    ((= typed "") suggested)
    ((= id "") (princ (strcat "\n" typed " has no letters or digits for a tag; using " suggested ".")) suggested)
    ((il-find-id kind id) (princ (strcat "\n" id " is taken; using " suggested ".")) suggested)
    (T id)
  )
)

;; True when the current space is a layout's paper space (not model space or a viewport in it).
(defun il-paper-space-p () (and (= (getvar "TILEMODE") 0) (= (getvar "CVPORT") 1)))

(defun il-ask (message default / answer)
  (setq answer (getstring T (strcat "\n" message (if (and default (/= default "")) (strcat " <" default ">") "") ": ")))
  (if (= answer "") default answer)
)

(defun il-today (/ date)
  (setq date (rtos (getvar "CDATE") 2 0))
  (strcat (substr date 1 4) "-" (substr date 5 2) "-" (substr date 7 2))
)

;; --- Geometry ---------------------------------------------------------------------------------

;; ((x y bulge) ...) of an LWPOLYLINE, and whether it is closed.
(defun il-lw-vertices (ename / data result point)
  (setq data (entget ename))
  (foreach item data
    (cond
      ((= (car item) 10) (setq point (list (cadr item) (caddr item) 0.0) result (cons point result)))
      ((and (= (car item) 42) result)
        (setq result (cons (list (car (car result)) (cadr (car result)) (cdr item)) (cdr result))))
    )
  )
  (reverse result)
)

;; Replace the vertices of LWPOLYLINE ENAME with VERTICES ((x y bulge) ...); widths reset, XData kept.
(defun il-lw-set-vertices (ename vertices / head tail seen data)
  (foreach group (entget ename)
    (cond
      ((= (car group) 10) (setq seen T))
      ((and seen (member (car group) '(40 41 42 91))))
      (seen (setq tail (cons group tail)))
      ((= (car group) 90) (setq head (cons (cons 90 (length vertices)) head)))
      (T (setq head (cons group head)))
    )
  )
  (foreach vertex vertices
    (setq data (append data (list (list 10 (car vertex) (cadr vertex)) '(40 . 0.0) '(41 . 0.0) (cons 42 (il-bulge vertex)))))
  )
  (entmod (append (reverse head) data (reverse tail)))
  (entupd ename)
)

(defun il-lw-closed (ename) (= 1 (logand 1 (cdr (assoc 70 (entget ename))))))

(defun il-point-in-polygon (point vertices / inside a b count index)
  (setq count (length vertices) index 0)
  (while (< index count)
    (setq a (nth index vertices) b (nth (rem (1+ index) count) vertices))
    (if (and (/= (> (cadr a) (cadr point)) (> (cadr b) (cadr point)))
             (< (car point) (+ (car a) (/ (* (- (car b) (car a)) (- (cadr point) (cadr a))) (- (cadr b) (cadr a))))))
      (setq inside (not inside))
    )
    (setq index (1+ index))
  )
  inside
)

(defun il-midpoint (vertices / a b)
  (setq a (car vertices) b (last vertices))
  (list (/ (+ (car a) (car b)) 2.0) (/ (+ (cadr a) (cadr b)) 2.0) 0.0)
)

(defun il-centroid (vertices / x y)
  (setq x 0.0 y 0.0)
  (foreach v vertices (setq x (+ x (car v)) y (+ y (cadr v))))
  (list (/ x (length vertices)) (/ y (length vertices)) 0.0)
)

;; Plan symbols are drawn in paper inches; insert them at the drawing's annotation scale.
(defun il-symbol-scale (/ scale)
  (setq scale (il-number (il-setting "symbol_scale")))
  (if (and scale (> scale 0)) scale (max 1.0 (getvar "DIMSCALE")))
)
