;;; il-route.lsp -- ilLumenate CAD toolkit: the geometry of ILROUTE (parallel wires on a shared path).
;;;
;;; Pure: no AutoCAD calls, so CI runs it. All wires start at a common HOME point, follow a shared path of
;;; horizontal and vertical legs in lanes SPACING apart, and leave it square to a leg, straight to their
;;; own connection point. Lanes are given out in the order the wires leave (the first to turn off is
;;; outermost on its side), so wires on one path do not cross.
;;;
;;; A leg is (origin direction size before first): it starts at ORIGIN and runs SIZE in DIRECTION (a unit
;;; vector); BEFORE is the shared path up to and including ORIGIN; wires leave no nearer than FIRST along
;;; it (nil: anywhere, also behind the origin). A corner is (x y 0.0 radius), so il-path-length and the
;;; other vertex functions read it as a straight vertex; il-route-round turns corners into arcs.

(setq *il-route-eps* 1e-6)

;; --- Vectors ----------------------------------------------------------------------------------

(defun il-left-of (dir) (list (- (cadr dir)) (car dir)))
(defun il-dot (a b) (+ (* (car a) (car b)) (* (cadr a) (cadr b))))
(defun il-minus (a b) (list (- (car a) (car b)) (- (cadr a) (cadr b))))
(defun il-times (dir size) (list (* size (car dir)) (* size (cadr dir))))
(defun il-plus (a b) (list (+ (car a) (car b)) (+ (cadr a) (cadr b))))

;; The horizontal or vertical unit vector from A towards B (the longer way of the two).
(defun il-heading (a b / dx dy)
  (setq dx (- (car b) (car a)) dy (- (cadr b) (cadr a)))
  (if (>= (abs dx) (abs dy))
    (list (if (minusp dx) -1.0 1.0) 0.0)
    (list 0.0 (if (minusp dy) -1.0 1.0))
  )
)

;; 1.0 when going DIR after HEADING turns left, -1.0 right, 0.0 straight on (or either is nil).
(defun il-turn (heading dir)
  (if (and heading dir) (il-dot (il-left-of heading) dir) 0.0)
)

(defun il-main-axis (main) (if (= main "v") '(0.0 1.0) '(1.0 0.0)))
(defun il-on-axis-p (dir main) (equal (abs (il-dot dir (il-main-axis main))) 1.0 *il-route-eps*))

;; POINTS without repeated points and without corners on a straight horizontal or vertical line. The
;; first and last points stay; where two points meet the later one is kept (with its radius).
(defun il-route-clean (points / result again)
  (foreach point points
    (setq again T)
    (while again
      (setq again nil)
      (cond
        ((and result (il-same-point (car result) point *il-route-eps*)) (setq result (cdr result) again T))
        ((and (cdr result)
              (or (and (equal (car (cadr result)) (car (car result)) *il-route-eps*) (equal (car (car result)) (car point) *il-route-eps*))
                  (and (equal (cadr (cadr result)) (cadr (car result)) *il-route-eps*) (equal (cadr (car result)) (cadr point) *il-route-eps*))))
          (setq result (cdr result) again T))
      )
    )
    (setq result (cons point result))
  )
  (reverse result)
)

;; --- The shared path --------------------------------------------------------------------------

;; The shared path from HOME through the picked CORNERS as horizontal and vertical legs. A corner less
;; than TOLERANCE out of line is taken as in line. Between corners that are not in line the path keeps
;; going the way it was heading and then turns; the first elbow runs along the MAIN axis ("h" or "v").
(defun il-route-trunk (home corners main tolerance / result at next heading first dx dy)
  (setq at (il-xy home) result (list at))
  (foreach corner corners
    (setq dx (- (car corner) (car at)) dy (- (cadr corner) (cadr at)))
    (if (or (> (abs dx) tolerance) (> (abs dy) tolerance))
      (progn
        (setq next (cond ((<= (abs dy) tolerance) (list (float (car corner)) (cadr at)))
                         ((<= (abs dx) tolerance) (list (car at) (float (cadr corner))))
                         (T (il-xy corner))))
        ;; FIRST is T when the horizontal part comes first.
        (setq first (cond ((null heading) (= main "h"))
                          ((/= (car heading) 0.0) (> (* (car heading) dx) 0.0))
                          (T (<= (* (cadr heading) dy) 0.0))))
        (setq result (cons (if first (list (car next) (cadr at)) (list (car at) (cadr next))) result))
        (setq result (reverse (il-route-clean (reverse (cons next result)))))
        (setq at next)
        (if (cdr result) (setq heading (il-heading (cadr result) (car result))))
      )
    )
  )
  (reverse result)
)

;; The legs wires can leave from: those of the shared path TRUNK, then one of no length at its end that
;; lets wires turn off either way there (both axes when there is no path, only a home point). LEAVE
;; "end" keeps every wire on the path to its last corner.
(defun il-route-legs (trunk main leave / legs before at size dir)
  (setq before (list (car trunk)) at (car trunk))
  (foreach next (cdr trunk)
    (setq size (distance at next) dir (il-heading at next))
    (setq legs (cons (list at dir size (reverse before) nil) legs))
    (setq before (cons next before) at next)
  )
  (setq before (reverse before))
  (cond
    ((null legs)
      (list (list at (il-main-axis main) 0.0 before nil)
            (list at (il-main-axis (if (= main "h") "v" "h")) 0.0 before nil)))
    (T
      (if (= leave "end")
        (setq legs (list (list (car (car legs)) dir size (nth 3 (car legs)) size)))
      )
      (reverse (cons (list at (il-main-axis (if (/= (car dir) 0.0) "v" "h")) 0.0 before nil) legs)))
  )
)

;; The leg of LEGS nearest POINT, measured square to the leg and past its ends; of two as near, the one
;; along MAIN: (leg-number along across). ALONG is where the wire leaves the leg, ACROSS how far POINT
;; is to its left (negative: right).
(defun il-route-pick (legs point main / number best best-cost best-main from along across cost)
  (setq number 0)
  (foreach leg legs
    (setq from (il-minus point (car leg)) along (il-dot from (cadr leg)) across (il-dot from (il-left-of (cadr leg))))
    (if (or (null (nth 4 leg)) (>= along (- (nth 4 leg) *il-route-eps*)))
      (progn
        (setq cost (+ (abs across) (max 0.0 (- along) (- along (caddr leg)))))
        (if (or (null best) (< cost (- best-cost *il-route-eps*))
                (and (<= cost (+ best-cost *il-route-eps*)) (not best-main) (il-on-axis-p (cadr leg) main)))
          (setq best (list number along across) best-cost cost best-main (il-on-axis-p (cadr leg) main))
        )
      )
    )
    (setq number (1+ number))
  )
  best
)

;; Where each wire leaves its leg, SPACING or more from the others on the same side of it. PICKS are
;; ((index leg-number along across) ...). The nearest point keeps its place; one behind it moves out to
;; the next free place (the wire then finishes with a short leg back to its point).
;; Returns ((index leg-number along across station) ...).
(defun il-route-stations (picks spacing / used side taken along out moved result)
  (foreach pick (vl-sort picks '(lambda (a b) (< (abs (cadddr a)) (abs (cadddr b)))))
    (setq along (caddr pick) side (list (cadr pick) (if (minusp (cadddr pick)) -1 1)))
    (setq taken (cdr (assoc side used)) out (if (minusp along) -1.0 1.0) moved T)
    (while moved
      (setq moved nil)
      (foreach place taken
        (if (< (abs (- along place)) (- spacing *il-route-eps*)) (setq along (+ place (* out spacing)) moved T))
      )
    )
    (setq used (il-put side (cons along taken) used))
    (setq result (cons (append pick (list along)) result))
  )
  (reverse result)
)

;; --- Lanes ------------------------------------------------------------------------------------

;; The legs of one wire: ((start-point direction shared) ...), SHARED for the ones it runs in a lane.
;; ROW is (index leg-number along across station); the wire ends at its connection point.
(defun il-route-wire-legs (row leg / before dir station across at result)
  (setq before (nth 3 leg) station (nth 4 row) across (cadddr row))
  (while (cdr before)
    (setq result (cons (list (car before) (il-heading (car before) (cadr before)) T) result) before (cdr before))
  )
  (setq dir (il-times (cadr leg) (if (minusp station) -1.0 1.0)) at (il-plus (car leg) (il-times (cadr leg) station)))
  (if (or result (> (abs station) *il-route-eps*)) (setq result (cons (list (car leg) dir T) result)))
  (setq result (cons (list at (il-times (il-left-of (cadr leg)) (if (minusp across) -1.0 1.0)) nil) result))
  (if (> (abs (- (caddr row) station)) *il-route-eps*)
    (setq result (cons (list (il-plus at (il-times (il-left-of (cadr leg)) across))
                             (il-times (cadr leg) (if (< (caddr row) station) -1.0 1.0)) nil)
                       result))
  )
  (reverse result)
)

;; True when wire centre line A runs left of B: where they part, A turns more to the left.
(defun il-route-left-p (a b / at heading da db la lb done answer)
  (setq at (car a) a (cdr a) b (cdr b))
  (while (not done)
    (setq da (if a (il-heading at (car a))) db (if b (il-heading at (car b))))
    (if (and da db (equal da db *il-route-eps*))
      (progn
        (setq la (distance at (car a)) lb (distance at (car b)) heading da)
        (cond
          ((equal la lb *il-route-eps*) (setq at (car a) a (cdr a) b (cdr b)))
          ((< la lb) (setq at (car a) a (cdr a)))
          (T (setq at (car b) b (cdr b)))
        )
      )
      (setq done T answer (> (il-turn heading da) (il-turn heading db)))
    )
  )
  answer
)

;; The corners of a wire with LEGS that runs in the lane LANE left of the shared path and ends at POINT.
;; Corners of the shared path share one centre (HIGH and LOW are the outermost lanes of the bundle), so
;; rounded wires stay evenly spaced round them; the tightest bend has RADIUS.
(defun il-route-corners (legs point lane high low radius / result before turn corner)
  (foreach leg legs
    (setq corner (il-plus (car leg) (if (caddr leg) (il-times (il-left-of (cadr leg)) lane) '(0.0 0.0))))
    (if (and before (caddr before)) (setq corner (il-plus corner (il-times (il-left-of (cadr before)) lane))))
    (setq turn (if before (il-turn (cadr before) (cadr leg)) 0.0))
    (setq result (cons (list (car corner) (cadr corner) 0.0
                             (cond ((or (null before) (null (caddr leg)) (<= radius 0.0)) radius)
                                   ((> turn 0.0) (+ radius (- high lane)))
                                   (T (+ radius (- lane low)))))
                       result)
          before leg)
  )
  (il-route-clean (reverse (cons (list (car point) (cadr point) 0.0 0.0) result)))
)

;; The middle of the part a wire runs alone (from the bundle's edge to its last corner): where its tag
;; reads without covering its neighbours.
(defun il-route-tag-point (row leg high low / across edge)
  (setq across (cadddr row) edge (max (abs high) (abs low)))
  (if (<= (abs across) edge) (setq edge 0.0))
  (append
    (il-plus (il-plus (car leg) (il-times (cadr leg) (nth 4 row)))
             (il-times (il-left-of (cadr leg)) (* (if (minusp across) -0.5 0.5) (+ (abs across) edge))))
    '(0.0))
)

;; Wires from HOME along the shared path through CORNERS to each of POINTS, for one MAIN axis:
;; (("index" . i) ("corners" . ((x y 0.0 radius) ...)) ("tag" . point)) for each point, in order.
(defun il-route-plan (home corners points spacing radius main leave / legs index picks wires bundles heading bundle lane high low result)
  (setq legs (il-route-legs (il-route-trunk home corners main spacing) main leave) index 0)
  (foreach point points
    (setq picks (cons (cons index (il-route-pick legs point main)) picks) index (1+ index))
  )
  ;; (row leg wire-legs centre-line)
  (foreach row (il-route-stations (reverse picks) spacing)
    (setq bundle (il-route-wire-legs row (nth (cadr row) legs)))
    (setq wires (cons (list row (nth (cadr row) legs) bundle
                            (il-route-clean (append (mapcar 'car bundle) (list (il-xy (nth (car row) points))))))
                      wires))
  )
  ;; Wires that leave the home point the same way share lanes, centred on the path.
  (foreach wire wires
    (setq heading (mapcar 'fix (cadr (car (caddr wire)))))
    (setq bundles (il-put heading (cons wire (il-get heading bundles)) bundles))
  )
  (foreach pair bundles
    (setq bundle (vl-sort (cdr pair) '(lambda (a b) (il-route-left-p (cadddr a) (cadddr b)))))
    (setq high (* spacing 0.5 (1- (length bundle))) low (- high) lane high)
    (foreach wire bundle
      (setq result (cons (list (cons "index" (car (car wire)))
                               (cons "corners" (il-route-corners (caddr wire) (nth (car (car wire)) points) lane high low radius))
                               (cons "tag" (il-route-tag-point (car wire) (cadr wire) high low)))
                         result)
            lane (- lane spacing))
    )
  )
  (vl-sort result '(lambda (a b) (< (il-get "index" a) (il-get "index" b))))
)

;; --- Choosing the direction -------------------------------------------------------------------

;; True when segments A-B and C-D (horizontal or vertical) cross, or run along each other closer than
;; NEAR. Meeting at an end is neither.
(defun il-route-clash-p (a b c d near / across-a across-c low high)
  (setq across-a (/= (car (il-heading a b)) 0.0) across-c (/= (car (il-heading c d)) 0.0))
  (cond
    ((and across-a (not across-c)) (il-route-cross-p a b c d))
    ((and across-c (not across-a)) (il-route-cross-p c d a b))
    (T
      ;; Parallel: compare them as horizontal ones.
      (if (not across-a) (setq a (reverse (il-xy a)) b (reverse (il-xy b)) c (reverse (il-xy c)) d (reverse (il-xy d))))
      (setq low (max (min (car a) (car b)) (min (car c) (car d))) high (min (max (car a) (car b)) (max (car c) (car d))))
      (and (< (abs (- (cadr a) (cadr c))) near) (> (- high low) near))
    )
  )
)

;; True when horizontal A-B and vertical C-D cross away from their ends.
(defun il-route-cross-p (a b c d)
  (and (< (+ (min (car a) (car b)) 0.001) (car c) (- (max (car a) (car b)) 0.001))
       (< (+ (min (cadr c) (cadr d)) 0.001) (cadr a) (- (max (cadr c) (cadr d)) 0.001)))
)

(defun il-route-paths-clash-p (one other near / rest found)
  (while (and (cdr one) (not found))
    (setq rest other)
    (while (and (cdr rest) (not found))
      (setq found (il-route-clash-p (car one) (cadr one) (car rest) (cadr rest) near) rest (cdr rest))
    )
    (setq one (cdr one))
  )
  found
)

;; How many pairs of WIRES cross or run together, plus how many times a wire passes over another's
;; connection point.
(defun il-route-clashes (wires points near / count left path end)
  (setq count 0 left wires)
  (foreach wire wires
    (setq left (cdr left) path (il-get "corners" wire) end (nth (il-get "index" wire) points))
    (foreach other left
      (if (il-route-paths-clash-p path (il-get "corners" other) near) (setq count (1+ count)))
    )
    (foreach point points
      (if (and (not (il-same-point point end near)) (< (il-distance-to-path path nil point) near)) (setq count (1+ count)))
    )
  )
  count
)

;; Wires from HOME to POINTS (see il-route-plan) with the best DIRECTION: "h" and "v" are used as they
;; are; anything else tries both and keeps the one with fewer clashes, then the shorter wires (a corner
;; counts as one spacing). (("clashes" . n) ("main" . axis) ("wires" . (...))).
(defun il-route (home corners points spacing radius direction leave / x y best best-cost wires clashes cost)
  (setq x (il-sum (mapcar '(lambda (p) (abs (- (car p) (car home)))) points))
        y (il-sum (mapcar '(lambda (p) (abs (- (cadr p) (cadr home)))) points)))
  (foreach main (cond ((member direction '("h" "v")) (list direction)) ((>= x y) '("h" "v")) (T '("v" "h")))
    (setq wires (il-route-plan home corners points spacing radius main leave))
    (setq clashes (il-route-clashes wires points (* 0.25 spacing)) cost 0.0)
    (foreach wire wires
      (setq cost (+ cost (il-get "length_in" (il-path-length (il-get "corners" wire) nil)) (* spacing (length (il-get "corners" wire)))))
    )
    (if (or (null best) (< clashes (il-get "clashes" best))
            (and (= clashes (il-get "clashes" best)) (< cost (- best-cost 0.001))))
      (setq best (list (cons "clashes" clashes) (cons "main" main) (cons "wires" wires)) best-cost cost)
    )
  )
  best
)

;; --- Drawing the corners ----------------------------------------------------------------------

;; CORNERS as polyline vertices ((x y bulge) ...): a corner with a radius becomes a quarter arc, cut down
;; where a leg is too short for it.
(defun il-route-round (corners / count index point before after radius in out result)
  (setq count (length corners) index 0)
  (foreach corner corners
    (setq point (il-xy corner) radius 0.0)
    (if (< 0 index (1- count))
      (progn
        (setq before (il-xy (nth (1- index) corners)) after (il-xy (nth (1+ index) corners)))
        (setq in (il-heading before point) out (il-heading point after))
        (setq radius (min (cadddr corner)
                          (/ (distance before point) (if (= index 1) 1.0 2.0))
                          (/ (distance point after) (if (= index (- count 2)) 1.0 2.0))))
      )
    )
    (if (> radius 0.01)
      (progn
        (setq before (il-plus point (il-times in (- radius))) after (il-plus point (il-times out radius)))
        (if (and result (il-same-point (car result) before *il-route-eps*)) (setq result (cdr result)))
        (setq result (cons (append after '(0.0))
                           (cons (append before (list (* (il-turn in out) (il-tan (/ *il-two-pi* 16.0))))) result)))
      )
      (if (not (and result (il-same-point (car result) point *il-route-eps*)))
        (setq result (cons (append point '(0.0)) result))
      )
    )
    (setq index (1+ index))
  )
  (reverse result)
)

;; CORNERS starting at HOME itself: the wire steps out square from there to its lane.
(defun il-route-meet (corners home radius)
  (il-route-clean
    (cons (list (car home) (cadr home) 0.0 0.0)
          (cons (list (car (car corners)) (cadr (car corners)) 0.0 radius) (cdr corners))))
)

;; --- Lengths ----------------------------------------------------------------------------------

(setq *il-wire-kinds* '(("lv" . "Class 2 low voltage") ("line" . "Line voltage") ("data" . "Data")))

(defun il-wire-feet (inches) (il-num->str (/ inches 12.0) 1))

;; The wires of a model as a schedule: a header, a row per wire (a fixture's circuit after its id), then
;; totals per kind and for all of them. Lengths are the drawn paths, as the package carries them.
(defun il-wire-rows (model / rows circuits end wires total)
  (foreach fixture (il-get "fixtures" model)
    (if (/= (il-str (il-get "circuit" fixture)) "") (setq circuits (cons (cons (il-get "id" fixture) (il-get "circuit" fixture)) circuits)))
  )
  (setq wires (vl-sort (il-get "wires" model) '(lambda (a b) (il-id-less (il-str (il-get "id" a)) (il-str (il-get "id" b))))))
  (setq rows (list '("WIRE" "FROM" "TO" "KIND" "LENGTH FT")))
  (foreach wire wires
    (setq rows (cons (append (list (il-str (il-get "id" wire)))
                             (mapcar '(lambda (key)
                                        (setq end (il-str (il-get key wire)))
                                        (if (assoc end circuits) (strcat end " ckt " (il-get end circuits)) end))
                                     '("from" "to"))
                             (list (cdr (assoc (il-get "kind" wire) *il-wire-kinds*)) (il-wire-feet (il-get "length_in" wire))))
                     rows))
  )
  (foreach kind *il-wire-kinds*
    (setq total (mapcar '(lambda (wire) (il-get "length_in" wire))
                        (vl-remove-if-not '(lambda (wire) (= (il-get "kind" wire) (car kind))) wires)))
    (if total (setq rows (cons (list "" "" (strcat (itoa (length total)) (if (cdr total) " wires" " wire")) (cdr kind) (il-wire-feet (il-sum total))) rows)))
  )
  (reverse (cons (list "TOTAL" "" (strcat (itoa (length wires)) (if (= (length wires) 1) " wire" " wires")) ""
                       (il-wire-feet (il-sum (mapcar '(lambda (wire) (il-get "length_in" wire)) wires))))
                 rows))
)
