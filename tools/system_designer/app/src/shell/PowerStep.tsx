import { useEffect, useMemo, useRef, useState, type DragEvent } from 'react';
import { useStore } from 'zustand';
import type { Cabinet, Design, Run, Zone } from '@ill/core-schemas/design';
import type { Equipment } from '@ill/core-schemas/project';
import {
  addControl,
  autoPowerControls,
  controlChoices,
  controlFeedOptions,
  controlInputOptions,
  controlLabel,
  controlSpecs,
  moveControl,
  removeControl,
  scheduleControlDrift,
  scheduleControlLines,
  scheduleIncompleteLines,
  setControlFeed,
  setControlInput,
  setDmx,
  setZoneControl,
  syncScheduleControls,
  zoneControlOptions,
} from '@ill/engine/controls';
import {
  addSupply,
  addZone,
  assignmentProblem,
  assignRuns,
  assignToCircuit,
  circuitProblem,
  capacity,
  channelRange,
  decoderPortFor,
  feedOf,
  fitSorted,
  FROM_CONFIGURATOR,
  FROM_SCHEDULE,
  moveSupply,
  outputLoads,
  powerShortfall,
  powerSpecs,
  removeSupply,
  removeZone,
  reviewHints,
  runElectrical,
  scheduleSupplyDrift,
  scheduleSupplyLines,
  setRunZone,
  setSupplyCircuit,
  syncScheduleSupplies,
  unassignRuns,
  updateZone,
  ZONE_METHODS,
  type PowerContext,
  type SupplyChoice,
} from '@ill/engine/power';
import { autoAssignReachable, placeConfiguratorSuppliesReachable, type Wiring } from '@ill/engine/autoAssign';
import { codeTables } from '@ill/data/codeTables';
import { vdLimits } from '@ill/engine/designCheck';
import { runRows, type RunRow } from '@ill/engine/runs';
import { addCabinet, distanceDefaults } from '@ill/engine/site';
import { DesignApiError, type DesignApi } from '../design/api';
import type { CatalogState } from '../design/catalog';
import type { DesignStore } from '../design/store';
import { CommitInput } from './fields';
import type { OpenDesign } from './open';
import { runEntities } from './checkTargets';

const DRAG_TYPE = 'application/x-ill-runs';
const watts = (value: number) => `${Number(value.toFixed(1))} W`;
const total = (runs: readonly Run[]) => runs.reduce((sum, run) => sum + run.watts, 0);

/**
 * Start a design from the schedule's own supplies and controls: place them, power the controls, fill the
 * outputs with the runs a wire can reach from them.
 */
function fromSchedule(
  design: Design,
  context: PowerContext,
  wiring: Wiring,
  defaults: ReturnType<typeof distanceDefaults>,
) {
  const cabinetFor = (spaceId: string) => addCabinet(design, spaceId, defaults);
  syncScheduleSupplies(design, context, cabinetFor);
  syncScheduleControls(design, context, cabinetFor);
  autoPowerControls(design, context);
  autoAssignReachable(design, context, wiring);
}

/**
 * The power board (plan §10.1–10.2, §10.5): unassigned runs on the left, cabinets with their supplies and
 * outputs on the right. Drag runs onto an output, or select them and use "Assign here" from the keyboard.
 * A refused assignment says why. Supplies are picked by fit from the eligible list; no prices (D6).
 *
 * The power supplies already on the fixture schedule come first: a design with no supplies starts from
 * them, with every run they can carry assigned. When they cannot carry every run the board says how much
 * is left; a supply added here becomes a schedule line when the design is added to the schedule.
 *
 * Controls work the same way: the schedule's controllers and decoders come in first, powered from their
 * cabinet's circuit or a supply output beside them. Decoder channels take runs like supply outputs, and
 * each zone names the control output that dims it, which is what the riser's control wiring follows.
 */
export function PowerStep({
  open,
  store,
  api,
  catalog,
  readOnly,
}: {
  open: OpenDesign;
  store: DesignStore;
  api: DesignApi;
  catalog: CatalogState;
  readOnly: boolean;
}) {
  const design = useStore(store, (s) => s.design);
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [error, setError] = useState('');
  const [picking, setPicking] = useState<string | null>(null);

  const context = useMemo<PowerContext | null>(
    () =>
      catalog.state === 'ready' ? { catalog: catalog.catalog.byId, lines: open.lines, builds: open.builds } : null,
    [catalog, open.lines, open.builds],
  );
  const defaults = useMemo(() => distanceDefaults(open.settings), [open.settings]);
  // What the Check step sizes wire with, so auto-assign never leaves a run on an output no wire reaches.
  const wiring = useMemo<Wiring | null>(
    () =>
      catalog.state === 'ready'
        ? {
            products: catalog.catalog.items,
            wires: catalog.catalog.wires,
            codeTables,
            lines: open.lines,
            limits: vdLimits(open.settings),
          }
        : null,
    [catalog, open.lines, open.settings],
  );
  const started = useRef(false);
  useEffect(() => {
    // A design with no supplies starts from the schedule's own, once, as one undoable edit.
    if (started.current || !context || !wiring || readOnly) return;
    const current = store.getState().design;
    if (!current) return;
    started.current = true;
    if (
      current.project.equipment.length ||
      (!scheduleSupplyLines(context).length && !scheduleControlLines(context).length)
    )
      return;
    store.getState().edit((draft) => {
      const value = draft as Design;
      fromSchedule(value, context, wiring, defaults);
    });
  }, [context, wiring, readOnly, store, defaults]);
  if (!design) return null;

  const change = (recipe: (draft: Design) => void) => {
    try {
      store.getState().edit((draft) => recipe(draft as Design));
      setError('');
      return true;
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : String(problem));
      return false;
    }
  };
  const keys = [...selected].filter((key) => design.runs.some((run) => run.key === key));
  const selectedRuns = design.runs.filter((run) => selected.has(run.key));
  const assign = (runKeys: string[], equipmentId: string, port: string) => {
    if (!context || !runKeys.length) return;
    if (change((draft) => assignRuns(draft, context, runKeys, equipmentId, port))) setSelected(new Set());
  };
  const assignToDecoder = (runKeys: string[], decoderId: string) => {
    if (!context || !runKeys.length) return;
    if (
      change((draft) =>
        assignRuns(draft, context, runKeys, decoderId, decoderPortFor(draft, context, runKeys, decoderId)),
      )
    )
      setSelected(new Set());
  };
  const toggle = (row: RunRow, on: boolean) =>
    setSelected((current) => {
      const next = new Set(current);
      for (const run of row.runs) {
        if (on) next.add(run.key);
        else next.delete(run.key);
      }
      return next;
    });
  const dragStart = (row: RunRow) => (event: DragEvent) => {
    const rowKeys = row.runs.map((run) => run.key);
    const dragged = rowKeys.every((key) => selected.has(key)) ? keys : rowKeys;
    event.dataTransfer.setData(DRAG_TYPE, JSON.stringify(dragged));
    event.dataTransfer.setData('text/plain', dragged.join(' '));
    event.dataTransfer.effectAllowed = 'move';
  };
  const dropKeys = (event: DragEvent): string[] => {
    try {
      const value: unknown = JSON.parse(event.dataTransfer.getData(DRAG_TYPE) || '[]');
      return Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : [];
    } catch {
      return [];
    }
  };

  const unassigned = design.runs.filter((run) => !run.assignment);
  const hints = reviewHints(design);
  const zones = new Map(design.zones.map((zone) => [zone.id, zone]));
  const hasAllocations = Object.values(open.builds).some((byName) =>
    Object.values(byName).some((build) => build.allocations.length),
  );

  return (
    <section aria-labelledby="ill-sd-power-title" className="ill-sd__power">
      <h2 id="ill-sd-power-title">Power</h2>
      <p className="ill-sd__muted">
        Put each run on a supply output. Drag a run onto an output, or select runs and choose “Assign here”. Supplies
        are listed by fit for the runs you selected; loads are checked against each supply’s usable rating.
      </p>
      {hints.length ? (
        <p className="ill-sd__banner" role="note" data-testid="review-hints">
          ilLumenate reviews this design before ordering: {hints.join(', ')}.
        </p>
      ) : null}
      {error ? (
        <p role="alert" className="ill-sd__error">
          {error}
        </p>
      ) : null}
      {catalog.state === 'loading' ? <p role="status">Loading the ilLumenate catalog…</p> : null}
      {catalog.state === 'error' ? (
        <p role="alert" className="ill-sd__error">
          {catalog.message}
        </p>
      ) : null}
      {context && wiring ? (
        <fieldset disabled={readOnly} className="ill-sd__fieldset">
          <div className="ill-sd__row">
            <span data-testid="assigned-count">
              {design.runs.length - unassigned.length} of {design.runs.length} runs assigned
            </span>
            {hasAllocations && !design.project.equipment.length && !scheduleSupplyLines(context).length ? (
              <button
                type="button"
                className="ill-sd__button ill-sd__button--quiet"
                onClick={() =>
                  change(
                    (draft) =>
                      void placeConfiguratorSuppliesReachable(
                        draft,
                        context,
                        (spaceId) => addCabinet(draft, spaceId, defaults),
                        wiring,
                      ),
                  )
                }
              >
                Start from configurator supplies
              </button>
            ) : null}
            {unassigned.length && design.project.equipment.length ? (
              <button
                type="button"
                className="ill-sd__button ill-sd__button--quiet"
                onClick={() => change((draft) => void autoAssignReachable(draft, context, wiring))}
              >
                Auto-assign runs
              </button>
            ) : null}
          </div>
          <ScheduleSupplies
            design={design}
            context={context}
            onSync={() =>
              change((draft) => {
                syncScheduleSupplies(draft, context, (spaceId) => addCabinet(draft, spaceId, defaults));
                autoPowerControls(draft, context);
                autoAssignReachable(draft, context, wiring);
              })
            }
            onSyncControls={() =>
              change((draft) => {
                syncScheduleControls(draft, context, (spaceId) => addCabinet(draft, spaceId, defaults));
                autoPowerControls(draft, context);
                autoAssignReachable(draft, context, wiring);
              })
            }
          />

          {keys.length ? (
            <div className="ill-sd__bulk" role="group" aria-label="Selected runs">
              <strong>
                {keys.length} {keys.length === 1 ? 'run' : 'runs'} selected · {watts(total(selectedRuns))}
              </strong>
              <select
                aria-label="Selected zone"
                value=""
                onChange={(event) =>
                  event.target.value &&
                  change((draft) =>
                    setRunZone(draft, context, keys, event.target.value === '-' ? undefined : event.target.value),
                  )
                }
              >
                <option value="">Put in zone…</option>
                <option value="-">No zone</option>
                {design.zones.map((zone) => (
                  <option key={zone.id} value={zone.id}>
                    {zone.name}
                  </option>
                ))}
              </select>
              {selectedRuns.some((run) => run.assignment) ? (
                <button
                  type="button"
                  className="ill-sd__button ill-sd__button--quiet"
                  onClick={() => change((draft) => unassignRuns(draft, keys)) && setSelected(new Set())}
                >
                  Unassign
                </button>
              ) : null}
              <button
                type="button"
                className="ill-sd__button ill-sd__button--quiet"
                onClick={() => setSelected(new Set())}
              >
                Clear selection
              </button>
            </div>
          ) : null}

          <div className="ill-sd__board">
            <div className="ill-sd__pool" aria-label="Unassigned runs" role="region">
              <h3>Unassigned runs</h3>
              {unassigned.length ? null : <p className="ill-sd__muted">Every run is on a supply.</p>}
              {design.site.spaces.map((space) => {
                const rows = runRows(unassigned.filter((run) => run.spaceId === space.id));
                if (!rows.length) return null;
                return (
                  <div key={space.id}>
                    <h4>{space.name}</h4>
                    <ul className="ill-sd__run-pool">
                      {rows.map((row) => (
                        <li
                          key={row.id}
                          draggable={!readOnly}
                          onDragStart={dragStart(row)}
                          data-testid={`pool-${row.id}`}
                          data-entity={runEntities(row.runs)}
                        >
                          <label>
                            <input
                              type="checkbox"
                              checked={row.runs.every((run) => selected.has(run.key))}
                              onChange={(event) => toggle(row, event.target.checked)}
                              aria-label={`Select ${row.label}`}
                            />
                            <ZoneDot zone={row.runs[0]!.zoneId ? zones.get(row.runs[0]!.zoneId) : undefined} />
                            <strong>{row.label}</strong>
                          </label>
                          <span className="ill-sd__muted">{watts(total(row.runs))}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                );
              })}
            </div>

            <div className="ill-sd__cabinets">
              {design.site.cabinets.length ? null : (
                <p className="ill-sd__muted">Add a cabinet on the Spaces step to hold supplies.</p>
              )}
              {design.site.cabinets.map((cabinet) => (
                <article key={cabinet.id} className="ill-sd__card" data-testid={`board-${cabinet.tag}`} data-entity={cabinet.id}>
                  <h3>
                    {cabinet.tag} · {cabinet.name}{' '}
                    <span className="ill-sd__muted">({cabinet.locationRating} location)</span>
                  </h3>
                  <CabinetLoad design={design} cabinet={cabinet} context={context} />
                  {design.project.equipment
                    .filter((supply) => supply.enclosure === cabinet.id && powerSpecs(context.catalog.get(supply.catalogId)))
                    .map((supply) => (
                      <SupplyCard
                        key={supply.id}
                        design={design}
                        supply={supply}
                        context={context}
                        selectedKeys={keys}
                        zones={zones}
                        onAssign={assign}
                        onDropKeys={dropKeys}
                        onUnassign={(runKeys) => change((draft) => unassignRuns(draft, runKeys))}
                        onRemove={() => change((draft) => removeSupply(draft, supply.id))}
                        onCircuit={(sourceId) => change((draft) => setSupplyCircuit(draft, supply.id, sourceId))}
                        onMove={(cabinetId) => change((draft) => moveSupply(draft, supply.id, cabinetId))}
                      />
                    ))}
                  {design.project.equipment
                    .filter(
                      (item) => item.enclosure === cabinet.id && !powerSpecs(context.catalog.get(item.catalogId)),
                    )
                    .map((control) => (
                      <ControlCard
                        key={control.id}
                        design={design}
                        control={control}
                        context={context}
                        selectedKeys={keys}
                        zones={zones}
                        change={change}
                        onAssign={(runKeys) => assignToDecoder(runKeys, control.id)}
                        onDropKeys={dropKeys}
                      />
                    ))}
                  {picking === cabinet.id ? (
                    <SupplyPicker
                      key={pickerKeys(selectedRuns, unassigned, cabinet)}
                      api={api}
                      schedule={open.schedule.name}
                      cabinet={cabinet}
                      runs={pickerRuns(selectedRuns, unassigned, cabinet)}
                      context={context}
                      deratePct={design.project.settings.psuDeratePct}
                      onPick={(catalogId) =>
                        change((draft) => void addSupply(draft, context, cabinet.id, catalogId)) && setPicking(null)
                      }
                      onClose={() => setPicking(null)}
                    />
                  ) : (
                    <button
                      type="button"
                      className="ill-sd__button ill-sd__button--quiet"
                      onClick={() => setPicking(cabinet.id)}
                    >
                      Add supply
                    </button>
                  )}
                  <ControlPicker
                    cabinet={cabinet}
                    context={context}
                    onPick={(catalogId) =>
                      change((draft) => {
                        const id = addControl(draft, context, cabinet.id, catalogId);
                        // Power it beside the supplies when one fits, as the schedule's own controls are.
                        if (draft.project.equipment.find((item) => item.id === id)?.fedFrom.ref === 'unassigned')
                          autoPowerControls(draft, context);
                      })
                    }
                  />
                </article>
              ))}
            </div>
          </div>

          {design.runs.some((run) => runElectrical(run, context).lineVoltage) ? (
            <article className="ill-sd__card" data-testid="line-circuits">
              <h3>Line-voltage fixtures</h3>
              <p className="ill-sd__muted">
                Line-voltage fixtures are fed straight from a panel circuit. Add circuits on the Spaces step.
              </p>
              {design.project.sources.map((source) => {
                const runs = design.runs.filter((run) => run.assignment?.equipmentId === source.id);
                const problem = keys.length ? circuitProblem(design, context, keys, source.id) : null;
                return (
                  <div
                    key={source.id}
                    className="ill-sd__output"
                    data-testid={`circuit-${source.tag}`}
                    data-entity={source.id}
                    onDragOver={(event) => event.preventDefault()}
                    onDrop={(event) => {
                      event.preventDefault();
                      const dropped = dropKeys(event);
                      if (dropped.length) change((draft) => assignToCircuit(draft, context, dropped, source.id));
                    }}
                  >
                    <div className="ill-sd__row">
                      <strong>{source.tag}</strong>
                      <span className="ill-sd__muted">
                        {source.panel}/{source.circuit} · {source.voltage} V · {source.breakerA} A ·{' '}
                        {watts(total(runs))}
                      </span>
                      <button
                        type="button"
                        className="ill-sd__pick"
                        disabled={!keys.length}
                        onClick={() =>
                          change((draft) => assignToCircuit(draft, context, keys, source.id)) && setSelected(new Set())
                        }
                      >
                        Assign here
                      </button>
                    </div>
                    {problem ? <p className="ill-sd__muted ill-sd__refusal">{problem}</p> : null}
                    {runs.length ? (
                      <ul className="ill-sd__assigned">
                        {runRows(runs).map((row) => (
                          <li key={row.id}>
                            {row.label} · {watts(total(row.runs))}
                            <button
                              type="button"
                              className="ill-sd__pick"
                              aria-label={`Unassign ${row.label}`}
                              onClick={() =>
                                change((draft) =>
                                  unassignRuns(
                                    draft,
                                    row.runs.map((run) => run.key),
                                  ),
                                )
                              }
                            >
                              ×
                            </button>
                          </li>
                        ))}
                      </ul>
                    ) : null}
                  </div>
                );
              })}
            </article>
          ) : null}

          <Zones
            design={design}
            context={context}
            onAdd={(method) => change((draft) => void addZone(draft, method))}
            onUpdate={(zoneId, changes) => change((draft) => updateZone(draft, zoneId, changes, context))}
            onControl={(zoneId, value) => change((draft) => setZoneControl(draft, context, zoneId, value))}
            onRemove={(zoneId) => change((draft) => removeZone(draft, zoneId))}
          />
        </fieldset>
      ) : null}
    </section>
  );
}

/**
 * The schedule's own supplies: offers to bring them in when the design and the schedule differ, and
 * warns when the supplies cannot carry every low-voltage run.
 */
function ScheduleSupplies({
  design,
  context,
  onSync,
  onSyncControls,
}: {
  design: Design;
  context: PowerContext;
  onSync(): void;
  onSyncControls(): void;
}) {
  const lines = scheduleSupplyLines(context);
  const drift = scheduleSupplyDrift(design, context);
  const controls = scheduleControlDrift(design, context);
  const incomplete = scheduleIncompleteLines(context);
  const short = powerShortfall(design, context);
  const onSchedule = lines.reduce((count, entry) => count + entry.line.qty, 0);
  return (
    <>
      {controls.missing || controls.extra ? (
        <div className="ill-sd__banner" role="note" data-testid="schedule-controls-drift">
          <span>
            {controls.missing
              ? `The fixture schedule lists ${controls.missing} ${controls.missing === 1 ? 'control' : 'controls'} not in this design yet.`
              : 'The controls on the fixture schedule changed.'}
          </span>{' '}
          <button type="button" className="ill-sd__button ill-sd__button--quiet" onClick={onSyncControls}>
            Use the schedule’s controls
          </button>
        </div>
      ) : null}
      {incomplete.length ? (
        <p className="ill-sd__banner" role="note" data-testid="schedule-incomplete">
          {incomplete.length === 1 ? 'Line' : 'Lines'} {incomplete.map((line) => line.lineId).join(', ')}{' '}
          {incomplete.length === 1 ? 'stays' : 'stay'} on the schedule but cannot be placed here: ilLumenate is still
          completing {incomplete.length === 1 ? 'its' : 'their'} product data.
        </p>
      ) : null}
      {drift.missing || drift.extra ? (
        <div className="ill-sd__banner" role="note" data-testid="schedule-supplies-drift">
          <span>
            {drift.missing
              ? `The fixture schedule lists ${drift.missing} power ${drift.missing === 1 ? 'supply' : 'supplies'} not in this design yet.`
              : 'The power supplies on the fixture schedule changed.'}
          </span>{' '}
          <button type="button" className="ill-sd__button ill-sd__button--quiet" onClick={onSync}>
            Use the schedule’s supplies
          </button>
        </div>
      ) : null}
      {short.runs.length && design.project.equipment.length ? (
        <p className="ill-sd__banner" role="alert" data-testid="power-shortfall">
          {short.runs.length} {short.runs.length === 1 ? 'run needs' : 'runs need'} {watts(short.watts)} more power.{' '}
          {onSchedule
            ? `The ${onSchedule} ${onSchedule === 1 ? 'supply' : 'supplies'} on the fixture schedule cannot carry ${short.runs.length === 1 ? 'it' : 'them'}. `
            : ''}
          Add a supply to a cabinet below; it is added to the schedule’s power supplies when you add the design to
          the schedule.
        </p>
      ) : null}
    </>
  );
}

function pickerRuns(selectedRuns: Run[], unassigned: Run[], cabinet: Cabinet): Run[] {
  if (selectedRuns.length) return selectedRuns;
  const here = unassigned.filter((run) => run.spaceId === cabinet.spaceId);
  return here.length ? here : unassigned;
}
const pickerKeys = (selectedRuns: Run[], unassigned: Run[], cabinet: Cabinet) =>
  pickerRuns(selectedRuns, unassigned, cabinet)
    .map((run) => run.key)
    .join(' ');

function ZoneDot({ zone }: { zone: Zone | undefined }) {
  if (!zone) return null;
  return <span className="ill-sd__zone-dot" style={{ background: zone.color }} title={zone.name} aria-hidden="true" />;
}

/** A load bar: share of the usable rating, with the 80% guide line (plan §10.1). */
function LoadBar({ load, usable, label }: { load: number; usable: number; label: string }) {
  const percent = usable > 0 ? (load / usable) * 100 : 0;
  return (
    <span className="ill-sd__load" title={label}>
      <span
        className={`ill-sd__load-bar${percent > 100 ? ' ill-sd__load-bar--over' : ''}`}
        role="meter"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={usable}
        aria-valuenow={Number(load.toFixed(1))}
      >
        <span style={{ width: `${Math.min(percent, 100)}%` }} />
        <span className="ill-sd__load-line" style={{ left: '80%' }} />
      </span>
      <span className="ill-sd__load-text">
        {watts(load)} of {watts(usable)}
      </span>
    </span>
  );
}

function CabinetLoad({ design, cabinet, context }: { design: Design; cabinet: Cabinet; context: PowerContext }) {
  const inside = design.project.equipment.filter((item) => item.enclosure === cabinet.id);
  const supplies = inside.filter((item) => powerSpecs(context.catalog.get(item.catalogId)));
  const controls = inside.length - supplies.length;
  if (!inside.length) return <p className="ill-sd__muted">No supplies yet.</p>;
  let load = 0;
  let heat = 0;
  for (const supply of supplies) {
    const supplyLoad = [...outputLoads(design, supply.id, new Set(), context.catalog).values()].reduce(
      (sum, value) => sum + value,
      0,
    );
    const specs = powerSpecs(context.catalog.get(supply.catalogId))!;
    load += supplyLoad;
    heat += supplyLoad * (1 / specs.efficiency - 1);
  }
  return (
    <p className="ill-sd__muted" data-testid={`cabinet-load-${cabinet.tag}`}>
      {supplies.length} {supplies.length === 1 ? 'supply' : 'supplies'}
      {controls ? ` · ${controls} ${controls === 1 ? 'control' : 'controls'}` : ''} · {watts(load)} load · about{' '}
      {watts(heat)} heat
    </p>
  );
}

function SupplyCard({
  design,
  supply,
  context,
  selectedKeys,
  zones,
  onAssign,
  onDropKeys,
  onUnassign,
  onRemove,
  onCircuit,
  onMove,
}: {
  design: Design;
  supply: Equipment;
  context: PowerContext;
  selectedKeys: string[];
  zones: Map<string, Zone>;
  onAssign(runKeys: string[], equipmentId: string, port: string): void;
  onDropKeys(event: DragEvent): string[];
  onUnassign(runKeys: string[]): void;
  onRemove(): void;
  onCircuit(sourceId: string | undefined): void;
  onMove(cabinetId: string): void;
}) {
  const [over, setOver] = useState<string | null>(null);
  const item = context.catalog.get(supply.catalogId);
  const specs = powerSpecs(item);
  const loads = outputLoads(design, supply.id, new Set(), context.catalog);
  const supplyLoad = [...loads.values()].reduce((sum, value) => sum + value, 0);
  const limits = specs ? capacity(specs, design.project.settings.psuDeratePct) : null;
  const sourceRef = design.project.sources.some((source) => source.id === supply.fedFrom.ref) ? supply.fedFrom.ref : '';
  const scheduleLine = supply.scheduleLine
    ? (context.lines.find((line) => line.key === supply.scheduleLine) ?? { lineId: null })
    : null;
  const devices = design.project.equipment.filter((device) => feedOf(design, device)?.supply.id === supply.id);
  return (
    <div className="ill-sd__supply" data-testid={`supply-${supply.tag}`} data-entity={supply.id}>
      <div className="ill-sd__row">
        <strong>{supply.tag}</strong>
        <span>{item?.model ?? supply.catalogId}</span>
        {specs?.outputV ? <span className="ill-sd__muted">{specs.outputV} V</span> : null}
        {supply.notes === FROM_CONFIGURATOR ? <span className="ill-sd__chip">From configurator</span> : null}
        {scheduleLine ? (
          <span className="ill-sd__chip ill-sd__chip--ok">
            {FROM_SCHEDULE}
            {scheduleLine.lineId ? ` · line ${scheduleLine.lineId}` : ''}
          </span>
        ) : null}
        {limits ? <LoadBar load={supplyLoad} usable={limits.usableW} label={`${supply.tag} load`} /> : null}
      </div>
      {!limits ? (
        <p className="ill-sd__error">This supply has incomplete catalog data; choose another.</p>
      ) : (
        <ul className="ill-sd__outputs">
          {limits.outputs.map((output) => {
            const runs = design.runs.filter(
              (run) => run.assignment?.equipmentId === supply.id && run.assignment.port === output.name,
            );
            const problem = selectedKeys.length
              ? assignmentProblem(design, context, selectedKeys, supply.id, output.name)
              : null;
            return (
              <li
                key={output.name}
                data-testid={`output-${supply.tag}-${output.name}`}
                className={over === output.name ? 'ill-sd__output ill-sd__output--over' : 'ill-sd__output'}
                onDragOver={(event) => {
                  event.preventDefault();
                  setOver(output.name);
                }}
                onDragLeave={() => setOver(null)}
                onDrop={(event) => {
                  event.preventDefault();
                  setOver(null);
                  onAssign(onDropKeys(event), supply.id, output.name);
                }}
              >
                <div className="ill-sd__row">
                  <span>{output.name}</span>
                  {output.class2 ? <span className="ill-sd__chip ill-sd__chip--ok">Class 2</span> : null}
                  <LoadBar
                    load={loads.get(output.name) ?? 0}
                    usable={output.usableW}
                    label={`${supply.tag} ${output.name} load`}
                  />
                  <button
                    type="button"
                    className="ill-sd__pick"
                    disabled={!selectedKeys.length}
                    onClick={() => onAssign(selectedKeys, supply.id, output.name)}
                  >
                    Assign here
                  </button>
                </div>
                {problem ? <p className="ill-sd__muted ill-sd__refusal">{problem}</p> : null}
                {devices.filter((device) => device.fedFrom.port === output.name).length ? (
                  <p className="ill-sd__muted" data-testid={`powers-${supply.tag}-${output.name}`}>
                    Powers{' '}
                    {devices
                      .filter((device) => device.fedFrom.port === output.name)
                      .map((device) => device.tag)
                      .join(', ')}
                  </p>
                ) : null}
                {runs.length ? (
                  <ul className="ill-sd__assigned">
                    {runRows(runs).map((row) => (
                      <li key={row.id}>
                        <ZoneDot zone={row.runs[0]!.zoneId ? zones.get(row.runs[0]!.zoneId) : undefined} />
                        {row.label} · {watts(total(row.runs))}
                        <button
                          type="button"
                          className="ill-sd__pick"
                          aria-label={`Unassign ${row.label}`}
                          onClick={() => onUnassign(row.runs.map((run) => run.key))}
                        >
                          ×
                        </button>
                      </li>
                    ))}
                  </ul>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
      <div className="ill-sd__row">
        <select
          aria-label={`${supply.tag} circuit`}
          value={sourceRef}
          onChange={(event) => onCircuit(event.target.value || undefined)}
        >
          <option value="">Not fed yet</option>
          {design.project.sources.map((source) => (
            <option key={source.id} value={source.id}>
              {source.panel}/{source.circuit} · {source.voltage} V
            </option>
          ))}
        </select>
        {design.site.cabinets.length > 1 ? (
          <select
            aria-label={`Move ${supply.tag} to`}
            value=""
            onChange={(event) => event.target.value && onMove(event.target.value)}
          >
            <option value="">Move to…</option>
            {design.site.cabinets
              .filter((cabinet) => cabinet.id !== supply.enclosure)
              .map((cabinet) => (
                <option key={cabinet.id} value={cabinet.id}>
                  {cabinet.tag} · {cabinet.name}
                </option>
              ))}
          </select>
        ) : null}
        {scheduleLine ? (
          <span className="ill-sd__muted">Change its quantity on the fixture schedule.</span>
        ) : (
          <button type="button" className="ill-sd__button ill-sd__button--quiet" onClick={onRemove}>
            Remove {supply.tag}
          </button>
        )}
      </div>
    </div>
  );
}

function SupplyPicker({
  api,
  schedule,
  cabinet,
  runs,
  context,
  deratePct,
  onPick,
  onClose,
}: {
  api: DesignApi;
  schedule: string;
  cabinet: Cabinet;
  runs: Run[];
  context: PowerContext;
  deratePct: number;
  onPick(catalogId: string): void;
  onClose(): void;
}) {
  const [state, setState] = useState<
    { state: 'loading' } | { state: 'error'; message: string } | { state: 'ready'; choices: SupplyChoice[] }
  >({ state: 'loading' });
  const runKeys = runs.map((run) => run.key).join(' ');
  const load = total(runs);
  const largest = Math.max(0, ...runs.map((run) => run.watts));

  useEffect(() => {
    if (!runKeys) return;
    let cancelled = false;
    api.eligibleSupplies({ schedule, runKeys: runKeys.split(' '), locationRating: cabinet.locationRating }).then(
      (rows) => {
        if (cancelled) return;
        const candidates = rows.map((row) => ({
          catalogId: row.catalog_id,
          ...(row.rank !== null ? { rank: row.rank } : {}),
        }));
        setState({ state: 'ready', choices: fitSorted(candidates, context, load, largest, deratePct) });
      },
      (problem: unknown) =>
        !cancelled &&
        setState({
          state: 'error',
          message: problem instanceof DesignApiError ? problem.message : 'Eligible supplies could not be loaded.',
        }),
    );
    return () => {
      cancelled = true;
    };
  }, [api, schedule, cabinet.locationRating, runKeys, context, load, largest, deratePct]);
  const shown = runKeys
    ? state
    : ({ state: 'error', message: 'Every run is assigned; select runs to find supplies for them.' } as const);

  return (
    <div className="ill-sd__picker" role="group" aria-label={`Add a supply to ${cabinet.tag}`}>
      <div className="ill-sd__row">
        <strong>Add a supply</strong>
        <span className="ill-sd__muted">
          For {runs.length} {runs.length === 1 ? 'run' : 'runs'} · {watts(load)} · {cabinet.locationRating} location
        </span>
        <button type="button" className="ill-sd__pick" onClick={onClose}>
          Close
        </button>
      </div>
      {shown.state === 'loading' ? <p role="status">Finding eligible supplies…</p> : null}
      {shown.state === 'error' ? <p className="ill-sd__error">{shown.message}</p> : null}
      {shown.state === 'ready' && !shown.choices.length ? (
        <p className="ill-sd__muted">No catalog supply fits these runs here. Contact your ilLumenate representative.</p>
      ) : null}
      {shown.state === 'ready' && shown.choices.length ? (
        <ul className="ill-sd__choices">
          {shown.choices.map((choice) => {
            const item = context.catalog.get(choice.catalogId)!;
            const specs = powerSpecs(item)!;
            return (
              <li key={choice.catalogId} data-testid={`choice-${choice.catalogId}`}>
                <div>
                  <strong>{item.model}</strong>
                  <span className="ill-sd__muted">
                    {' '}
                    {specs.outputV} V · {watts(choice.usableW)} usable · {specs.outputs.length}{' '}
                    {specs.outputs.length === 1 ? 'output' : 'outputs'}
                    {specs.outputs.some((output) => output.class2) ? ' · Class 2' : ''}
                    {specs.dimming.length ? ` · ${specs.dimming.join(', ')}` : ''}
                  </span>
                </div>
                <span className={`ill-sd__chip${choice.fits ? ' ill-sd__chip--ok' : ''}`}>
                  {choice.fits
                    ? 'Carries these runs'
                    : Number.isFinite(choice.count)
                      ? `Needs ${choice.count}`
                      : 'A run is larger than its outputs'}
                </span>
                <button
                  type="button"
                  className="ill-sd__button ill-sd__button--quiet"
                  disabled={!Number.isFinite(choice.count)}
                  onClick={() => onPick(choice.catalogId)}
                >
                  Add {item.model}
                </button>
              </li>
            );
          })}
        </ul>
      ) : null}
    </div>
  );
}

/** Add a catalog control (controller, decoder, converter, dimmer) to a cabinet. */
function ControlPicker({
  cabinet,
  context,
  onPick,
}: {
  cabinet: Cabinet;
  context: PowerContext;
  onPick(catalogId: string): void;
}) {
  const choices = controlChoices(context);
  if (!choices.length) return null;
  return (
    <select
      aria-label={`Add a control to ${cabinet.tag}`}
      value=""
      onChange={(event) => event.target.value && onPick(event.target.value)}
    >
      <option value="">Add a control…</option>
      {choices.map((item) => (
        <option key={item.id} value={item.id}>
          {controlLabel(item)} · {item.model}
        </option>
      ))}
    </select>
  );
}

/**
 * A control in a cabinet: its power, its control input, the zones it dims, its DMX address and, for a
 * decoder, the runs on its channels (drag runs onto it, or select them and use "Assign here").
 */
function ControlCard({
  design,
  control,
  context,
  selectedKeys,
  zones,
  change,
  onAssign,
  onDropKeys,
}: {
  design: Design;
  control: Equipment;
  context: PowerContext;
  selectedKeys: string[];
  zones: Map<string, Zone>;
  change(recipe: (draft: Design) => void): boolean;
  onAssign(runKeys: string[]): void;
  onDropKeys(event: DragEvent): string[];
}) {
  const [over, setOver] = useState(false);
  const item = context.catalog.get(control.catalogId);
  const specs = controlSpecs(item);
  const scheduleLine = control.scheduleLine
    ? (context.lines.find((line) => line.key === control.scheduleLine) ?? { lineId: null })
    : null;
  const feeds = specs ? controlFeedOptions(design, context, control.id) : [];
  const feedValue = control.fedFrom.port ? `${control.fedFrom.ref}::${control.fedFrom.port}` : control.fedFrom.ref;
  const inputs = specs ? controlInputOptions(design, context, control.id) : [];
  const inputValue = control.controlFrom
    ? `${control.controlFrom.ref}${control.controlFrom.port ? `::${control.controlFrom.port}` : ''}`
    : '';
  const dims = design.zones.filter((zone) => zone.control?.equipmentId === control.id);
  const decoder = specs?.kind === 'decoder' ? specs : null;
  const runs = design.runs.filter((run) => run.assignment?.equipmentId === control.id);
  const byPort = new Map<string, Run[]>();
  for (const run of runs) byPort.set(run.assignment!.port, [...(byPort.get(run.assignment!.port) ?? []), run]);
  const used = new Set<number>();
  for (const port of byPort.keys()) {
    const range = channelRange(port);
    if (range) for (let channel = range[0]; channel <= range[1]; channel += 1) used.add(channel);
  }
  const free = decoder
    ? Array.from({ length: decoder.channels }, (_, index) => index + 1).filter((channel) => !used.has(channel))
    : [];
  let problem: string | null = null;
  if (decoder && selectedKeys.length)
    try {
      problem = assignmentProblem(
        design,
        context,
        selectedKeys,
        control.id,
        decoderPortFor(design, context, selectedKeys, control.id),
      );
    } catch (refusal) {
      problem = refusal instanceof Error ? refusal.message : String(refusal);
    }
  const others = design.site.cabinets.filter((cabinet) => cabinet.id !== control.enclosure);
  const number = (text: string) => (text.trim() === '' ? NaN : Number(text));

  return (
    <div
      className={over ? 'ill-sd__supply ill-sd__output--over' : 'ill-sd__supply'}
      data-testid={`control-${control.tag}`}
      data-entity={control.id}
      onDragOver={
        decoder
          ? (event) => {
              event.preventDefault();
              setOver(true);
            }
          : undefined
      }
      onDragLeave={decoder ? () => setOver(false) : undefined}
      onDrop={
        decoder
          ? (event) => {
              event.preventDefault();
              setOver(false);
              const dropped = onDropKeys(event);
              if (dropped.length) onAssign(dropped);
            }
          : undefined
      }
    >
      <div className="ill-sd__row">
        <strong>{control.tag}</strong>
        <span>{item?.model ?? control.catalogId}</span>
        <span className="ill-sd__chip">{controlLabel(item)}</span>
        {scheduleLine ? (
          <span className="ill-sd__chip ill-sd__chip--ok">
            {FROM_SCHEDULE}
            {scheduleLine.lineId ? ` · line ${scheduleLine.lineId}` : ''}
          </span>
        ) : null}
      </div>
      {!specs ? <p className="ill-sd__error">This product has incomplete catalog data; it cannot be wired yet.</p> : null}
      {specs ? (
        <div className="ill-sd__row">
          <select
            aria-label={`${control.tag} power`}
            value={feeds.some((option) => option.value === feedValue) ? feedValue : ''}
            onChange={(event) => change((draft) => setControlFeed(draft, context, control.id, event.target.value || undefined))}
          >
            <option value="">Not powered yet</option>
            {feeds.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
          {inputs.length || inputValue ? (
            <select
              aria-label={`${control.tag} control input`}
              value={inputValue}
              onChange={(event) =>
                change((draft) => setControlInput(draft, context, control.id, event.target.value || undefined))
              }
            >
              <option value="">No control input</option>
              {inputs.map((option) => (
                <option key={option.value} value={option.value}>
                  Control from {option.label}
                </option>
              ))}
            </select>
          ) : null}
        </div>
      ) : null}
      {!feeds.length && specs ? (
        <p className="ill-sd__muted">
          {decoder || specs.kind === 'controller' && specs.inputType === 'DC'
            ? 'Add a supply to this cabinet to power it.'
            : 'Put this cabinet on a circuit to power it.'}
        </p>
      ) : null}
      {dims.length ? (
        <p className="ill-sd__muted" data-testid={`dims-${control.tag}`}>
          Dims {dims.map((zone) => `${zone.name} (${zone.control!.port})`).join(', ')}
        </p>
      ) : null}
      {control.dmx ? (
        <div className="ill-sd__row" role="group" aria-label={`${control.tag} DMX address`}>
          <span className="ill-sd__muted">DMX</span>
          <CommitInput
            label={`${control.tag} universe`}
            type="number"
            min={1}
            value={control.dmx.universe}
            onCommit={(text) => change((draft) => setDmx(draft, control.id, { universe: number(text) }))}
          />
          <CommitInput
            label={`${control.tag} start address`}
            value={control.dmx.startAddress}
            onCommit={(text) =>
              change((draft) =>
                setDmx(draft, control.id, {
                  startAddress: text.trim().toLowerCase() === 'auto' || !text.trim() ? 'auto' : number(text),
                }),
              )
            }
          />
          <label>
            <input
              type="checkbox"
              checked={control.dmx.terminatorPresent === true}
              onChange={(event) =>
                change((draft) => setDmx(draft, control.id, { terminatorPresent: event.target.checked }))
              }
            />{' '}
            End-of-line terminator
          </label>
        </div>
      ) : null}
      {decoder ? (
        <div className="ill-sd__output" data-testid={`channels-${control.tag}`}>
          <div className="ill-sd__row">
            <span>
              {decoder.channels} channels · {free.length ? `free ${free.map((channel) => `CH${channel}`).join(', ')}` : 'all in use'}
            </span>
            {feedOf(design, control) ? null : <span className="ill-sd__muted">Power it to carry runs</span>}
            <button
              type="button"
              className="ill-sd__pick"
              disabled={!selectedKeys.length}
              onClick={() => onAssign(selectedKeys)}
            >
              Assign here
            </button>
          </div>
          {problem ? <p className="ill-sd__muted ill-sd__refusal">{problem}</p> : null}
          {byPort.size ? (
            <ul className="ill-sd__assigned">
              {[...byPort].map(([port, onPort]) =>
                runRows(onPort).map((row) => (
                  <li key={`${port}-${row.id}`}>
                    <ZoneDot zone={row.runs[0]!.zoneId ? zones.get(row.runs[0]!.zoneId) : undefined} />
                    {port} · {row.label} · {watts(total(row.runs))}
                    <button
                      type="button"
                      className="ill-sd__pick"
                      aria-label={`Unassign ${row.label}`}
                      onClick={() =>
                        change((draft) =>
                          unassignRuns(
                            draft,
                            row.runs.map((run) => run.key),
                          ),
                        )
                      }
                    >
                      ×
                    </button>
                  </li>
                )),
              )}
            </ul>
          ) : null}
        </div>
      ) : null}
      <div className="ill-sd__row">
        {others.length ? (
          <select
            aria-label={`Move ${control.tag} to`}
            value=""
            onChange={(event) => event.target.value && change((draft) => moveControl(draft, control.id, event.target.value))}
          >
            <option value="">Move to…</option>
            {others.map((cabinet) => (
              <option key={cabinet.id} value={cabinet.id}>
                {cabinet.tag} · {cabinet.name}
              </option>
            ))}
          </select>
        ) : null}
        {scheduleLine ? (
          <span className="ill-sd__muted">Change its quantity on the fixture schedule.</span>
        ) : (
          <button
            type="button"
            className="ill-sd__button ill-sd__button--quiet"
            onClick={() => change((draft) => removeControl(draft, control.id))}
          >
            Remove {control.tag}
          </button>
        )}
      </div>
    </div>
  );
}

function Zones({
  design,
  context,
  onAdd,
  onUpdate,
  onControl,
  onRemove,
}: {
  design: Design;
  context: PowerContext;
  onAdd(method: Zone['method']): void;
  onUpdate(zoneId: string, changes: Partial<Pick<Zone, 'name' | 'method'>>): void;
  onControl(zoneId: string, value: string | undefined): void;
  onRemove(zoneId: string): void;
}) {
  const { zones, runs } = design;
  return (
    <article className="ill-sd__card" data-testid="zones">
      <h3>Control zones</h3>
      <p className="ill-sd__muted">
        Runs in a zone dim together. Phase-cut and 0-10V zones need supplies that accept that dimming; each output feeds
        one zone. DMX zones dim through decoder channels. Choose the control output that dims each zone; the riser
        draws its control wiring from that.
      </p>
      {zones.map((zone) => {
        const options = zoneControlOptions(design, context, zone);
        const value = zone.control ? `${zone.control.equipmentId}::${zone.control.port}` : '';
        return (
          <div key={zone.id} className="ill-sd__row" data-testid={`zone-${zone.id}`}>
            <ZoneDot zone={zone} />
            <CommitInput label={`${zone.name} name`} value={zone.name} onCommit={(name) => onUpdate(zone.id, { name })} />
            <select
              aria-label={`${zone.name} method`}
              value={zone.method}
              onChange={(event) => onUpdate(zone.id, { method: event.target.value as Zone['method'] })}
            >
              {ZONE_METHODS.map((method) => (
                <option key={method.id} value={method.id}>
                  {method.label}
                </option>
              ))}
            </select>
            {options.length || value ? (
              <select
                aria-label={`${zone.name} control`}
                value={value}
                onChange={(event) => onControl(zone.id, event.target.value || undefined)}
              >
                <option value="">No control yet</option>
                {options.map((option) => (
                  <option key={option.value} value={option.value}>
                    Dimmed by {option.label}
                  </option>
                ))}
              </select>
            ) : null}
            <span className="ill-sd__muted">{runs.filter((run) => run.zoneId === zone.id).length} runs</span>
            <button type="button" className="ill-sd__button ill-sd__button--quiet" onClick={() => onRemove(zone.id)}>
              Remove
            </button>
          </div>
        );
      })}
      <select
        aria-label="Add zone"
        value=""
        onChange={(event) => event.target.value && onAdd(event.target.value as Zone['method'])}
      >
        <option value="">Add a zone…</option>
        {ZONE_METHODS.map((method) => (
          <option key={method.id} value={method.id}>
            {method.label}
          </option>
        ))}
      </select>
    </article>
  );
}
