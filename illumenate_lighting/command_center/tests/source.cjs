// The Command Center page JS as the server inlines it: every page/src/*.js part joined in name order
// (command_center/assets.py does the same join).
const fs = require('fs'), path = require('path');
const SRC = path.join(__dirname, '../page/src');
module.exports = () => fs.readdirSync(SRC).filter(f => f.endsWith('.js')).sort().map(f => fs.readFileSync(path.join(SRC, f), 'utf8')).join('');
