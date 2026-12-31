import { z } from 'zod';
import { EnvChoiceSchema } from './design';

/**
 * The draw-to-quote package (`ilq/2`, CAD toolkit plan 1.5): what was drawn in AutoCAD, never prices.
 *
 * The toolkit sends geometry and run styles; the portal import makes the schedule lines (configured
 * builds), so lengths here are raw path lengths in inches and the server snaps and splits them. The
 * `erp` keys come back in the import receipt and are written into the drawing's XData, so a re-import
 * updates the same lines. Python validates against the JSON Schema exported from this file.
 */
export const ILQ_SCHEMA = 'ilq/2';
export const ILQ_MAX_RUNS = 1000;
export const ILQ_MAX_BYTES = 5 * 1024 * 1024;
/** A multi-run group's member limit, copies included: the portal group engine's (`group_contract`). */
export const ILQ_MAX_GROUP_MEMBERS = 12;

/** A CAD id: run, room, cabinet, PSU or wire tag (`L1-01`, `CAB-1`, `PS-01`, `W-01`). */
export const CadIdSchema = z.string().regex(/^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$/);
const HandleSchema = z.string().regex(/^[0-9A-Fa-f]{1,16}$/);
const HashSchema = z.string().regex(/^[0-9a-f]{64}$/);
const Text = (max: number) => z.string().max(max);
const Inches = z.number().finite().positive().max(1_000_000);

export const ILQ_FAMILIES = ['LED Tape', 'COB Tape', 'LED Neon', 'Linear Fixture', 'Extrusion Kit', 'Custom'] as const;
export const TAPE_FAMILIES = ['LED Tape', 'COB Tape', 'LED Neon'] as const;
/** What a custom style is, for the schedule line it becomes when it is not mapped to a preset. */
export const CUSTOM_BASE_FAMILIES = ['LED Tape', 'COB Tape', 'LED Neon', 'Linear Fixture', 'Extrusion Kit', 'Other'] as const;
export const CUSTOM_CODE = /^[A-Z0-9][A-Z0-9-]{0,23}$/;

/**
 * A style the user built in CAD without a catalog template (`family: 'Custom'`, `template` = its code).
 * Its numbers only drive drawing hints; on import it is mapped to a preset, or becomes a custom line
 * for Sales to price. Never prices.
 */
export const IlqCustomStyleSchema = z
  .object({
    code: z.string().regex(CUSTOM_CODE),
    label: z.string().trim().min(1).max(140),
    family: z.enum(CUSTOM_BASE_FAMILIES),
    color: z.number().int().min(1).max(255).nullish(),
    w_per_ft: z.number().finite().nonnegative().max(1000).nullish(),
    voltage_v: z.number().finite().positive().max(1000).nullish(),
    cut_in: z.number().finite().positive().max(1000).nullish(),
    max_run_ft: z.number().finite().positive().max(10_000).nullish(),
    part_number: Text(140).nullish(),
    notes: Text(1000).nullish(),
  })
  .strict();
export type IlqCustomStyle = z.infer<typeof IlqCustomStyleSchema>;

const SelectionsSchema = z.record(z.string().max(80), z.unknown());

/** Which front end wrote the package (WP 1.1). Absent on 0.4.x AutoCAD packages; the server derives it. */
export const ILQ_SOURCE_TOOLS = ['autocad', 'dxf', 'bluebeam', 'web'] as const;
export const ILQ_SOURCE_INPUTS = ['ilq', 'dxf', 'pdf', 'csv'] as const;
export const IlqSourceSchema = z
  .object({
    tool: z.enum(ILQ_SOURCE_TOOLS),
    version: Text(40),
    platform: Text(80).nullish(),
    input: z.enum(ILQ_SOURCE_INPUTS),
  })
  .strict();
export type IlqSource = z.infer<typeof IlqSourceSchema>;

/**
 * How far a sheet's scale can be trusted (WP 1.3): `verified` was calibrated in the tool (ILSCALE, a
 * calibrated PDF viewport), `declared` only has units set, `unverified` has neither.
 */
export const SCALE_STATUSES = ['verified', 'declared', 'unverified'] as const;
export const IlqScaleSchema = z
  .object({
    status: z.enum(SCALE_STATUSES),
    /** Drawing inches per page unit, when the tool knows it. */
    ratio: z.number().finite().positive().nullish(),
    unit: Text(20).nullish(),
    /** A known length the user confirmed against the drawing. */
    check_dimension_in: Inches.nullish(),
  })
  .strict();

/** A sheet: an AutoCAD layout or level, or a PDF page (A7). */
export const IlqSheetSchema = z
  .object({
    id: CadIdSchema,
    label: Text(120).default(''),
    page: z.number().int().min(1).max(500).nullish(),
    scale: IlqScaleSchema,
  })
  .strict();
export type IlqSheet = z.infer<typeof IlqSheetSchema>;

/** How a run's id was assigned, so a re-import can trust an `xdata` match more than a `proposed` one (G2). */
export const RUN_IDENTITIES = ['xdata', 'dxf_handle', 'markup_name', 'csv_row', 'proposed'] as const;

/** Counted items (supply locations, controls, third-party fixtures) from tools that only count (C4). */
export const IlqCountSchema = z
  .object({
    item: z.string().trim().min(1).max(140),
    kind: z.enum(['psu', 'control', 'other']),
    qty: z.number().int().min(1).max(100_000),
    sheet: CadIdSchema.nullish(),
    room: CadIdSchema.nullish(),
    tag: CadIdSchema.nullish(),
  })
  .strict();
export type IlqCount = z.infer<typeof IlqCountSchema>;

/** The style a run is drawn in: a configuration preset, or a template with its selections (D: Q4). */
export const IlqStyleSchema = z
  .object({
    preset: Text(140).optional(),
    family: z.enum(ILQ_FAMILIES),
    template: z.string().min(1).max(140),
    selections: SelectionsSchema.default({}),
    /** The preset's own segments: feed and leader defaults; drawn lengths replace theirs. */
    segments: z.array(z.record(z.string(), z.unknown())).max(50).optional(),
    /** Extrusion Kit styles: the tape built into the kit (Q5, a kit line plus a tape build). */
    tape: z
      .object({
        family: z.enum(TAPE_FAMILIES),
        template: z.string().min(1).max(140),
        selections: SelectionsSchema.default({}),
      })
      .strict()
      .optional(),
    /** `Custom` styles only: what the user defined in CAD. */
    custom: IlqCustomStyleSchema.optional(),
  })
  .strict();
export type IlqStyle = z.infer<typeof IlqStyleSchema>;

export const IlqSegmentSchema = z
  .object({
    path_length_in: Inches,
    /** Feed direction at the start of the first segment (the template's Feed Direction value). */
    start_feed: Text(60).nullish(),
    lead_length_in: z.number().finite().nonnegative().max(10_000).nullish(),
    end_type: z.enum(['ENDCAP', 'JUMPER']).default('ENDCAP'),
    jumper_length_in: z.number().finite().nonnegative().max(10_000).nullish(),
    /** Smallest arc radius on this segment's path, for the bend check; null when straight. */
    min_arc_radius_in: z.number().finite().positive().nullish(),
  })
  .strict();
export type IlqSegment = z.infer<typeof IlqSegmentSchema>;

export const IlqErpKeysSchema = z
  .object({
    line_key: Text(140).nullish(),
    configured_name: Text(140).nullish(),
    config_hash: Text(140).nullish(),
  })
  .strict();

export const IlqRunSchema = z
  .object({
    id: CadIdSchema,
    handle: HandleSchema,
    room: CadIdSchema.nullish(),
    sheet: CadIdSchema.nullish(),
    identity: z.enum(RUN_IDENTITIES).nullish(),
    /** The schedule Type (`line_id`) the run belongs to, e.g. `L1`. */
    fixture_type: z.string().trim().min(1).max(140),
    location: Text(140).nullish(),
    style: IlqStyleSchema,
    segments: z.array(IlqSegmentSchema).min(1).max(50),
    feed: z
      .object({
        method: z.enum(['end', 'double-end', 'center', 'multi-feed']).default('end'),
        point_handles: z.array(HandleSchema).max(20).default([]),
      })
      .strict()
      .default({ method: 'end', point_handles: [] }),
    cabinet: CadIdSchema.nullish(),
    psu_hint: Text(140).nullish(),
    notes: Text(1000).nullish(),
    /**
     * Identical runs stacked on this drawn path (shelves above each other): each copy is one member of
     * the run's group. Only a run in a group may have more than one.
     */
    copies: z.number().int().min(1).max(ILQ_MAX_GROUP_MEMBERS).default(1),
    /** The member label stem ("Shelf" gives "Shelf 1", "Shelf 2"…); the run id when blank. */
    label: Text(60).nullish(),
    erp: IlqErpKeysSchema.default({}),
  })
  .strict();
export type IlqRun = z.infer<typeof IlqRunSchema>;

/** How a group's included supplies may share outputs (`power_planner` allocation modes). */
export const GROUP_ALLOCATIONS = ['per_run', 'grouped'] as const;

/**
 * Runs quoted as one multi-run group line (`ilL-Configured-Group`): one schedule Type, room, style and
 * power plan for every member. A member is a drawn run, or one copy of a stacked run.
 */
export const IlqGroupSchema = z
  .object({
    id: CadIdSchema,
    handle: HandleSchema,
    fixture_type: z.string().trim().min(1).max(140),
    room: CadIdSchema.nullish(),
    sheet: CadIdSchema.nullish(),
    location: Text(140).nullish(),
    runs: z.array(CadIdSchema).min(1).max(ILQ_MAX_GROUP_MEMBERS),
    power: z
      .object({
        include_supplies: z.boolean().default(true),
        allocation: z.enum(GROUP_ALLOCATIONS).default('grouped'),
        override_max_run_ft: z.number().finite().positive().max(10_000).nullish(),
      })
      .strict()
      .default({ include_supplies: true, allocation: 'grouped' }),
    notes: Text(1000).nullish(),
    erp: IlqErpKeysSchema.default({}),
  })
  .strict();
export type IlqGroup = z.infer<typeof IlqGroupSchema>;

/** Zone control methods: the System Designer's zone methods (`ZoneSchema.method`). */
export const ZONE_METHODS = [
  'phase-forward',
  'phase-reverse',
  '0-10V',
  'DALI-2',
  'DMX512',
  'CRMX-wireless',
  'Lutron-QS',
  'Lutron-EcoSystem',
  'none',
] as const;

/** A controller, decoder or other control placed in the drawing (controls in v1, PRD question 7). */
export const IlqControlSchema = z
  .object({
    id: CadIdSchema,
    handle: HandleSchema,
    item_code: z.string().trim().min(1).max(140),
    cabinet: CadIdSchema.nullish(),
    room: CadIdSchema.nullish(),
    dmx: z
      .object({
        universe: z.number().int().min(1).max(63999),
        start_address: z.union([z.number().int().min(1).max(512), z.literal('auto')]).default('auto'),
      })
      .strict()
      .nullish(),
    /** Another control this one takes its signal from (a DMX controller feeding a decoder). */
    control_from: CadIdSchema.nullish(),
    notes: Text(1000).nullish(),
    erp: IlqErpKeysSchema.default({}),
  })
  .strict();
export type IlqControl = z.infer<typeof IlqControlSchema>;

/** Runs dimmed together, and the control output that dims them. */
export const IlqZoneSchema = z
  .object({
    id: CadIdSchema,
    name: z.string().trim().min(1).max(120),
    method: z.enum(ZONE_METHODS),
    control: z.object({ id: CadIdSchema, port: z.string().trim().min(1).max(60) }).strict().nullish(),
    runs: z.array(CadIdSchema).max(1000).default([]),
  })
  .strict();
export type IlqZone = z.infer<typeof IlqZoneSchema>;

/** A fixture type's code: its schedule Type, upper case (`D1`, `F12-EM-2700`). */
export const FIXTURE_TYPE_CODE = /^[A-Z0-9][A-Z0-9-]{0,19}$/;
export const ILQ_MAX_FIXTURE_TYPES = 500;
export const ILQ_MAX_FIXTURES = 10_000;
export const THIRD_PARTY_DRIVES = ['CV', 'CC', 'Integral Driver'] as const;

/**
 * The other-manufacturer fields of a schedule line, shared by `fixture_types` and `other_lines`.
 * On import a field that is absent leaves the line's value alone; `null` clears it (ILTYPE `-`).
 * The portal's dealer-data rules (watts, voltages, drive) are checked by the import preview, so a
 * bad value is a row error there rather than a refused package.
 */
const OtherFixtureFields = {
  manufacturer_name: z.string().trim().min(1).max(140),
  fixture_model_number: Text(140).nullish(),
  trim_info: Text(140).nullish(),
  housing_model_number: Text(140).nullish(),
  driver_model_number: Text(140).nullish(),
  lamp_info: Text(140).nullish(),
  other_finish: Text(140).nullish(),
  dimming_protocol: Text(140).nullish(),
  input_voltage: Text(140).nullish(),
  watts_each: z.number().finite().nonnegative().nullish(),
  input_voltage_v: z.number().finite().positive().nullish(),
  voltage_class: z.enum(['Low Voltage', 'Line Voltage']).nullish(),
  third_party_drive: z.enum(THIRD_PARTY_DRIVES).nullish(),
  third_party_ma: z.number().finite().positive().max(10_000).nullish(),
  third_party_dimming: Text(140).nullish(),
  notes: Text(1000).nullish(),
};

const Point = z.tuple([z.number().finite(), z.number().finite()]);
/**
 * Plain symbol geometry, relative to the insertion point: what the library keeps and redraws. Units
 * follow the type's size rule: `symbol` types are in paper inches (the size on a sheet plotted at
 * symbol scale 1, like the toolkit's own symbols; AutoCAD multiplies by the drawing's symbol scale),
 * `real` types in true drawing inches.
 */
export const IlqSymbolEntitySchema = z.discriminatedUnion('kind', [
  z.object({ kind: z.literal('line'), a: Point, b: Point }).strict(),
  z.object({ kind: z.literal('circle'), c: Point, r: z.number().finite().positive() }).strict(),
  z
    .object({
      kind: z.literal('arc'),
      c: Point,
      r: z.number().finite().positive(),
      start: z.number().finite(),
      end: z.number().finite(),
    })
    .strict(),
  z.object({ kind: z.literal('pline'), points: z.array(Point).min(2).max(500), closed: z.boolean().default(false) }).strict(),
  z
    .object({
      kind: z.literal('text'),
      at: Point,
      height: z.number().finite().positive(),
      text: z.string().min(1).max(250),
      rotation: z.number().finite().default(0),
    })
    .strict(),
]);
export type IlqSymbolEntity = z.infer<typeof IlqSymbolEntitySchema>;
export const IlqSymbolSchema = z.object({ entities: z.array(IlqSymbolEntitySchema).min(1).max(500) }).strict();

/** Another manufacturer's fixture drawn as a block (ILTYPE): one schedule line, its count drawn. */
export const IlqFixtureTypeSchema = z
  .object({
    code: z.string().regex(FIXTURE_TYPE_CODE),
    description: Text(140).nullish(),
    /** A variant names the type it was made from (D1-EM from D1). */
    base: z.string().regex(FIXTURE_TYPE_CODE).nullish(),
    /** The portal library type it came from, and the version placed. */
    library: z.object({ id: z.string().trim().min(1).max(140), version: z.number().int().positive() }).strict().nullish(),
    /** `symbol`: scales with the drawing's symbol scale; `real`: drawn at true size. */
    size_rule: z.enum(['symbol', 'real']).default('symbol'),
    /** Stamped by ILRECEIPT: a renamed type finds its schedule line by it. */
    line_key: Text(140).nullish(),
    spec_sheet_url: z.string().url().max(500).nullish(),
    ...OtherFixtureFields,
    symbol: IlqSymbolSchema.nullish(),
  })
  .strict();
export type IlqFixtureType = z.infer<typeof IlqFixtureTypeSchema>;

/** One placed instance of a fixture type: counted, never priced. */
export const IlqFixtureSchema = z
  .object({
    id: CadIdSchema,
    type: z.string().regex(FIXTURE_TYPE_CODE),
    handle: HandleSchema,
    sheet: CadIdSchema.nullish(),
    room: CadIdSchema.nullish(),
    at: Point,
    rotation: z.number().finite().default(0),
    label: Text(60).nullish(),
    mount: Text(60).nullish(),
    aim: Text(60).nullish(),
    circuit: Text(60).nullish(),
    zone: Text(60).nullish(),
    note: Text(250).nullish(),
  })
  .strict();
export type IlqFixture = z.infer<typeof IlqFixtureSchema>;

export const IlqPackageSchema = z
  .object({
    schema: z.literal(ILQ_SCHEMA),
    toolkit: z.object({ version: Text(40), platform: Text(80) }).strict(),
    source: IlqSourceSchema.optional(),
    sheets: z.array(IlqSheetSchema).max(500).default([]),
    catalog: z
      .object({ snapshot_hash: HashSchema, hash: HashSchema.nullish(), generated_at: Text(40) })
      .strict(),
    target: z
      .object({
        schedule: Text(140).default(''),
        schedule_version: z.number().int().nonnegative().default(0),
        project: Text(140).default(''),
      })
      .strict(),
    drawing: z
      .object({
        file: z.string().min(1).max(260),
        rev: z.number().int().nonnegative(),
        hash: z.string().regex(/^sha256:[0-9a-f]{64}$/),
        units: z.literal('in'),
        scale_verified: z.boolean(),
      })
      .strict(),
    rooms: z
      .array(
        z
          .object({
            id: CadIdSchema,
            name: z.string().trim().min(1).max(120),
            level: Text(60).default(''),
            env: EnvChoiceSchema.default('dry-concealed'),
            sheet: CadIdSchema.nullish(),
          })
          .strict(),
      )
      .max(500)
      .default([]),
    cabinets: z
      .array(
        z
          .object({
            id: CadIdSchema,
            room: CadIdSchema.nullish(),
            location_rating: z.enum(['Dry', 'Damp', 'Wet']).default('Dry'),
            access_note: Text(300).default(''),
          })
          .strict(),
      )
      .max(200)
      .default([]),
    runs: z.array(IlqRunSchema).max(ILQ_MAX_RUNS),
    psus: z
      .array(
        z
          .object({
            id: CadIdSchema,
            cabinet: CadIdSchema.nullish(),
            item_code: Text(140).nullish(),
            runs: z.array(CadIdSchema).max(200).default([]),
          })
          .strict(),
      )
      .max(500)
      .default([]),
    wire_paths: z
      .array(
        z
          .object({
            id: CadIdSchema,
            from: CadIdSchema,
            to: CadIdSchema,
            kind: z.enum(['lv', 'line', 'data']),
            path_length_in: Inches,
          })
          .strict(),
      )
      .max(2000)
      .default([]),
    controls: z.array(IlqControlSchema).max(500).default([]),
    counts: z.array(IlqCountSchema).max(2000).default([]),
    zones: z.array(IlqZoneSchema).max(500).default([]),
    groups: z.array(IlqGroupSchema).max(500).default([]),
    check: z
      .object({
        errors: z.number().int().nonnegative(),
        warnings: z.number().int().nonnegative(),
        overrides: z
          .array(z.object({ code: Text(60), ref: Text(60), note: z.string().min(3).max(1000) }).strict())
          .max(500)
          .default([]),
      })
      .strict(),
    other_lines: z
      .array(
        z
          .object({
            fixture_type: z.string().trim().min(1).max(140),
            qty: z.number().int().min(1).max(1_000_000),
            location: Text(140).nullish(),
            ...OtherFixtureFields,
          })
          .strict(),
      )
      .max(500)
      .default([]),
    fixture_types: z.array(IlqFixtureTypeSchema).max(ILQ_MAX_FIXTURE_TYPES).default([]),
    fixtures: z.array(IlqFixtureSchema).max(ILQ_MAX_FIXTURES).default([]),
  })
  .strict()
  .superRefine((pkg, ctx) => {
    const unique = (items: { id: string }[], path: string) => {
      const seen = new Set<string>();
      items.forEach((item, index) => {
        if (seen.has(item.id))
          ctx.addIssue({ code: 'custom', path: [path, index, 'id'], message: `Duplicate id: ${item.id}` });
        seen.add(item.id);
      });
      return seen;
    };
    const sheets = unique(pkg.sheets, 'sheets');
    const rooms = unique(pkg.rooms, 'rooms');
    const usedSheets = new Set<string>();
    const knownSheet = (sheet: string | null | undefined, path: (string | number)[]) => {
      if (!sheet) return;
      usedSheets.add(sheet);
      if (!sheets.has(sheet)) ctx.addIssue({ code: 'custom', path, message: `Unknown sheet: ${sheet}` });
    };
    pkg.rooms.forEach((room, index) => knownSheet(room.sheet, ['rooms', index, 'sheet']));
    const cabinets = unique(pkg.cabinets, 'cabinets');
    const runs = unique(pkg.runs, 'runs');
    const psus = unique(pkg.psus, 'psus');
    unique(pkg.wire_paths, 'wire_paths');
    const handles = new Set<string>();
    pkg.cabinets.forEach((cabinet, index) => {
      if (cabinet.room && !rooms.has(cabinet.room))
        ctx.addIssue({ code: 'custom', path: ['cabinets', index, 'room'], message: `Unknown room: ${cabinet.room}` });
    });
    pkg.runs.forEach((run, index) => {
      if (run.room && !rooms.has(run.room))
        ctx.addIssue({ code: 'custom', path: ['runs', index, 'room'], message: `Unknown room: ${run.room}` });
      knownSheet(run.sheet, ['runs', index, 'sheet']);
      if (run.cabinet && !cabinets.has(run.cabinet))
        ctx.addIssue({ code: 'custom', path: ['runs', index, 'cabinet'], message: `Unknown cabinet: ${run.cabinet}` });
      const handle = run.handle.toUpperCase();
      if (handles.has(handle))
        ctx.addIssue({ code: 'custom', path: ['runs', index, 'handle'], message: `Duplicate handle: ${run.handle}` });
      handles.add(handle);
      if (run.style.family === 'Extrusion Kit' && !run.style.tape)
        ctx.addIssue({ code: 'custom', path: ['runs', index, 'style', 'tape'], message: 'A kit style needs its tape' });
      if (run.style.family === 'Custom' && !run.style.custom)
        ctx.addIssue({ code: 'custom', path: ['runs', index, 'style', 'custom'], message: 'A custom style needs its definition' });
      if (run.style.family !== 'Custom' && run.style.custom)
        ctx.addIssue({ code: 'custom', path: ['runs', index, 'style', 'custom'], message: 'Only a Custom style has a definition' });
      if (run.style.custom && run.style.custom.code !== run.style.template)
        ctx.addIssue({ code: 'custom', path: ['runs', index, 'style', 'template'], message: 'A custom style is named by its code' });
    });
    pkg.psus.forEach((psu, index) => {
      if (psu.cabinet && !cabinets.has(psu.cabinet))
        ctx.addIssue({ code: 'custom', path: ['psus', index, 'cabinet'], message: `Unknown cabinet: ${psu.cabinet}` });
      psu.runs.forEach((run, position) => {
        if (!runs.has(run))
          ctx.addIssue({ code: 'custom', path: ['psus', index, 'runs', position], message: `Unknown run: ${run}` });
      });
    });
    const controls = unique(pkg.controls, 'controls');
    unique(pkg.zones, 'zones');
    for (const id of controls)
      if (runs.has(id) || psus.has(id) || cabinets.has(id))
        ctx.addIssue({ code: 'custom', path: ['controls'], message: `Control id is used elsewhere: ${id}` });
    pkg.controls.forEach((control, index) => {
      if (control.cabinet && !cabinets.has(control.cabinet))
        ctx.addIssue({ code: 'custom', path: ['controls', index, 'cabinet'], message: `Unknown cabinet: ${control.cabinet}` });
      if (control.room && !rooms.has(control.room))
        ctx.addIssue({ code: 'custom', path: ['controls', index, 'room'], message: `Unknown room: ${control.room}` });
      if (control.control_from && (!controls.has(control.control_from) || control.control_from === control.id))
        ctx.addIssue({ code: 'custom', path: ['controls', index, 'control_from'], message: `Unknown control: ${control.control_from}` });
      const handle = control.handle.toUpperCase();
      if (handles.has(handle))
        ctx.addIssue({ code: 'custom', path: ['controls', index, 'handle'], message: `Duplicate handle: ${control.handle}` });
      handles.add(handle);
    });
    const zoned = new Set<string>();
    pkg.zones.forEach((zone, index) => {
      if (zone.control && !controls.has(zone.control.id))
        ctx.addIssue({ code: 'custom', path: ['zones', index, 'control', 'id'], message: `Unknown control: ${zone.control.id}` });
      zone.runs.forEach((run, position) => {
        if (!runs.has(run))
          ctx.addIssue({ code: 'custom', path: ['zones', index, 'runs', position], message: `Unknown run: ${run}` });
        else if (zoned.has(run))
          ctx.addIssue({ code: 'custom', path: ['zones', index, 'runs', position], message: `Run is in two zones: ${run}` });
        zoned.add(run);
      });
    });
    const groups = unique(pkg.groups, 'groups');
    for (const id of groups)
      if (runs.has(id) || psus.has(id) || cabinets.has(id) || controls.has(id))
        ctx.addIssue({ code: 'custom', path: ['groups'], message: `Group id is used elsewhere: ${id}` });
    const copiesOf = new Map(pkg.runs.map((run) => [run.id, run.copies ?? 1]));
    const grouped = new Set<string>();
    pkg.groups.forEach((group, index) => {
      if (group.room && !rooms.has(group.room))
        ctx.addIssue({ code: 'custom', path: ['groups', index, 'room'], message: `Unknown room: ${group.room}` });
      knownSheet(group.sheet, ['groups', index, 'sheet']);
      const handle = group.handle.toUpperCase();
      if (handles.has(handle))
        ctx.addIssue({ code: 'custom', path: ['groups', index, 'handle'], message: `Duplicate handle: ${group.handle}` });
      handles.add(handle);
      let members = 0;
      group.runs.forEach((run, position) => {
        if (!runs.has(run))
          ctx.addIssue({ code: 'custom', path: ['groups', index, 'runs', position], message: `Unknown run: ${run}` });
        else if (grouped.has(run))
          ctx.addIssue({ code: 'custom', path: ['groups', index, 'runs', position], message: `Run is in two groups: ${run}` });
        grouped.add(run);
        members += copiesOf.get(run) ?? 1;
      });
      if (members > ILQ_MAX_GROUP_MEMBERS)
        ctx.addIssue({
          code: 'custom',
          path: ['groups', index, 'runs'],
          message: `A group holds at most ${ILQ_MAX_GROUP_MEMBERS} runs, copies included; this one has ${members}`,
        });
    });
    pkg.runs.forEach((run, index) => {
      if ((run.copies ?? 1) > 1 && !grouped.has(run.id))
        ctx.addIssue({ code: 'custom', path: ['runs', index, 'copies'], message: `Stacked run ${run.id} is in no group` });
    });
    pkg.counts.forEach((count, index) => {
      knownSheet(count.sheet, ['counts', index, 'sheet']);
      if (count.room && !rooms.has(count.room))
        ctx.addIssue({ code: 'custom', path: ['counts', index, 'room'], message: `Unknown room: ${count.room}` });
    });
    if (pkg.drawing.scale_verified)
      pkg.sheets.forEach((sheet, index) => {
        if (usedSheets.has(sheet.id) && sheet.scale.status !== 'verified')
          ctx.addIssue({
            code: 'custom',
            path: ['sheets', index, 'scale', 'status'],
            message: `Drawing says its scale is verified but sheet ${sheet.id} is ${sheet.scale.status}`,
          });
      });
    // Fixture types: one code space with other lines, runs and groups (a schedule Type each).
    const codes = new Map<string, string>();
    const claim = (code: string, owner: string, path: (string | number)[]) => {
      const key = code.trim().toUpperCase();
      const holder = codes.get(key);
      if (holder && holder !== owner)
        ctx.addIssue({ code: 'custom', path, message: `Type ${code} is used by ${holder} and ${owner}` });
      if (!holder) codes.set(key, owner);
    };
    pkg.runs.forEach((run) => claim(run.fixture_type, 'a run', ['runs']));
    pkg.groups.forEach((group) => claim(group.fixture_type, 'a run', ['groups']));
    const otherCodes = new Set<string>();
    pkg.other_lines.forEach((line, index) => {
      const key = line.fixture_type.trim().toUpperCase();
      if (otherCodes.has(key))
        ctx.addIssue({ code: 'custom', path: ['other_lines', index, 'fixture_type'], message: `Duplicate other line: ${line.fixture_type}` });
      otherCodes.add(key);
      claim(line.fixture_type, 'an other line', ['other_lines', index, 'fixture_type']);
    });
    const types = new Set<string>();
    pkg.fixture_types.forEach((type, index) => {
      if (types.has(type.code))
        ctx.addIssue({ code: 'custom', path: ['fixture_types', index, 'code'], message: `Duplicate fixture type: ${type.code}` });
      types.add(type.code);
      claim(type.code, 'a fixture type', ['fixture_types', index, 'code']);
    });
    pkg.fixture_types.forEach((type, index) => {
      if (type.base && (type.base === type.code || !types.has(type.base)))
        ctx.addIssue({ code: 'custom', path: ['fixture_types', index, 'base'], message: `Unknown base type: ${type.base}` });
    });
    const counted = new Set<string>();
    const fixtureIds = new Set<string>();
    pkg.fixtures.forEach((fixture, index) => {
      if (fixtureIds.has(fixture.id))
        ctx.addIssue({ code: 'custom', path: ['fixtures', index, 'id'], message: `Duplicate id: ${fixture.id}` });
      fixtureIds.add(fixture.id);
      if (!types.has(fixture.type))
        ctx.addIssue({ code: 'custom', path: ['fixtures', index, 'type'], message: `Unknown fixture type: ${fixture.type}` });
      counted.add(fixture.type);
      knownSheet(fixture.sheet, ['fixtures', index, 'sheet']);
      if (fixture.room && !rooms.has(fixture.room))
        ctx.addIssue({ code: 'custom', path: ['fixtures', index, 'room'], message: `Unknown room: ${fixture.room}` });
      const handle = fixture.handle.toUpperCase();
      if (handles.has(handle))
        ctx.addIssue({ code: 'custom', path: ['fixtures', index, 'handle'], message: `Duplicate handle: ${fixture.handle}` });
      handles.add(handle);
    });
    pkg.fixture_types.forEach((type, index) => {
      if (!counted.has(type.code))
        ctx.addIssue({ code: 'custom', path: ['fixture_types', index, 'code'], message: `Fixture type ${type.code} has no fixtures` });
    });
    const ends = new Set([...runs, ...psus, ...cabinets, ...controls, ...groups, ...fixtureIds]);
    pkg.wire_paths.forEach((wire, index) => {
      for (const end of ['from', 'to'] as const)
        if (!ends.has(wire[end]))
          ctx.addIssue({ code: 'custom', path: ['wire_paths', index, end], message: `Unknown end: ${wire[end]}` });
    });
  });
export type IlqPackage = z.infer<typeof IlqPackageSchema>;

export function ilqJsonSchema() {
  return z.toJSONSchema(IlqPackageSchema, { target: 'draft-2020-12', unrepresentable: 'any', io: 'input' });
}
