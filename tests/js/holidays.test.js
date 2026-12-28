const { describe, it } = require('node:test');
const assert = require('node:assert/strict');
const Core = require('../../timetable-core.js');

const TERMS = Core.mergeTerms([
    { year: 2026, term: 4, start: '2026-10-12', end: '2026-12-17' },
    { year: 2027, term: 1, start: '2027-01-28', end: '2027-04-09', studentStart: '2027-02-03' }
], []);
const at = (y, m, d, h = 10) => new Date(y, m - 1, d, h);
const MESSAGE = 'School holidays - Term 1 starts Wednesday 03/02/2027';

describe('school holidays', () => {
    it('runs from the day after term to the day before students return', () => {
        assert.equal(Core.getHolidayMessage(TERMS, at(2026, 12, 17)), null);
        assert.equal(Core.getHolidayMessage(TERMS, at(2026, 12, 18, 0)), MESSAGE);
        assert.equal(Core.getHolidayMessage(TERMS, at(2027, 2, 2, 23)), MESSAGE);
        assert.equal(Core.getHolidayMessage(TERMS, at(2027, 2, 3, 0)), null);
    });

    it('shows after the last lesson of term, but not earlier in term', () => {
        assert.equal(Core.getHolidayMessage(TERMS, at(2026, 12, 17, 16), at(2027, 2, 3)), MESSAGE);
        assert.equal(Core.getHolidayMessage(TERMS, at(2026, 12, 16, 16), at(2026, 12, 17)), null);
    });

    it('says nothing when the dates are unknown or a term is missing', () => {
        assert.equal(Core.getHolidayMessage([], at(2027, 1, 5)), null);
        assert.equal(Core.getHolidayMessage(TERMS, at(2027, 4, 12)), null);
        const gap = Core.mergeTerms([TERMS[0], { year: 2027, term: 2, start: '2027-04-27', end: '2027-07-02' }], []);
        assert.equal(Core.getHolidayMessage(gap, at(2027, 1, 5)), null);
    });

    it('uses Sentral dates but keeps the manual student return date', () => {
        const merged = Core.mergeTerms([{ year: 2027, term: 1, start: '2027-01-28', end: '2027-04-09', studentStart: '2027-02-03' }],
            [{ year: 2027, term: 1, start: '2027-01-29', end: '2027-04-08' }, { year: 2027, term: 2, start: 'bad', end: '2027-07-02' }]);
        assert.equal(merged.length, 1);
        assert.equal(merged[0].end, '2027-04-08');
        assert.equal(merged[0].firstDay, '2027-02-03');
    });

    it('marks every holiday date as a non-school day', () => {
        const calendar = Core.getHolidayCalendar(TERMS);
        assert.equal(Core.toDateKey(calendar[0].date), '2026-12-18');
        assert.equal(Core.toDateKey(calendar.at(-1).date), '2027-02-02');
        assert.equal(Core.toDateKey(Core.getNextSchoolDay(at(2026, 12, 17), calendar, Core.DEFAULT_CONFIG)), '2027-02-03');
    });
});
