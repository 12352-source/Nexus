let allJobs = [];
let activeTab = 'jobs';
let refreshTimer = null;

document.addEventListener('DOMContentLoaded', () => {
    checkStatus();
    loadJobs();
    loadRuns();
    refreshTimer = setInterval(() => {
        checkStatus();
        if (activeTab === 'jobs') {
            loadJobs(false);
        } else {
            loadRuns(false);
        }
    }, 4000);
});

async function checkStatus() {
    try {
        const res = await fetch('/api/status');
        if (!res.ok) throw new Error('Status offline');
        const data = await res.json();

        const badge = document.getElementById('system-status-badge');
        if (data.scheduler_running) {
            badge.className = 'px-2.5 py-1 rounded-full bg-emerald-950/70 border border-emerald-700/60 text-emerald-300 font-medium flex items-center';
            badge.innerHTML = '<span class="w-2 h-2 rounded-full bg-emerald-400 mr-2 animate-pulse"></span> Engine Active';
        } else {
            badge.className = 'px-2.5 py-1 rounded-full bg-rose-950/70 border border-rose-700/60 text-rose-300 font-medium flex items-center';
            badge.innerHTML = '<span class="w-2 h-2 rounded-full bg-rose-400 mr-2"></span> Stopped';
        }

        document.getElementById('db-name').textContent = data.database_type;
        document.getElementById('stat-total-jobs').textContent = data.total_jobs_count;
        document.getElementById('stat-active-jobs').textContent = data.active_jobs_count;
        document.getElementById('stat-total-runs').textContent = data.total_runs_count;
        document.getElementById('stat-platform').textContent = data.platform;
        document.getElementById('jobs-count-tab').textContent = data.total_jobs_count;
    } catch (e) {
        const badge = document.getElementById('system-status-badge');
        badge.className = 'px-2.5 py-1 rounded-full bg-rose-950/70 border border-rose-700/60 text-rose-300 font-medium flex items-center';
        badge.innerHTML = '<span class="w-2 h-2 rounded-full bg-rose-400 mr-2"></span> Disconnected';
    }
}

async function loadJobs(showLoading = true) {
    const tbody = document.getElementById('jobs-table-body');
    if (showLoading && allJobs.length === 0) {
        tbody.innerHTML = `<tr><td colspan="6" class="px-5 py-8 text-center text-slate-400"><i class="fa-solid fa-spinner fa-spin mr-2"></i> Loading jobs...</td></tr>`;
    }

    try {
        const res = await fetch('/api/jobs');
        allJobs = await res.json();
        renderJobsTable(allJobs);
    } catch (e) {
        console.error('Error loading jobs:', e);
        if (showLoading) {
            tbody.innerHTML = `<tr><td colspan="6" class="px-5 py-8 text-center text-rose-400">Failed to load jobs.</td></tr>`;
        }
    }
}

function renderJobsTable(jobs) {
    const tbody = document.getElementById('jobs-table-body');
    if (!jobs || jobs.length === 0) {
        tbody.innerHTML = `<tr><td colspan="6" class="px-5 py-8 text-center text-slate-500">No jobs configured yet. Click "+ New Job" to create one.</td></tr>`;
        return;
    }

    tbody.innerHTML = jobs.map(job => {
        const typeColors = {
            powershell: 'bg-blue-900/60 text-blue-300 border-blue-700',
            batch: 'bg-amber-900/60 text-amber-300 border-amber-700',
            python: 'bg-emerald-900/60 text-emerald-300 border-emerald-700',
            shell: 'bg-purple-900/60 text-purple-300 border-purple-700'
        };
        const badgeClass = typeColors[job.script_type.toLowerCase()] || 'bg-slate-700 text-slate-300';

        const statusColors = {
            success: 'bg-emerald-900/60 text-emerald-300 border-emerald-700',
            failed: 'bg-rose-900/60 text-rose-300 border-rose-700',
            running: 'bg-amber-900/60 text-amber-300 border-amber-700 animate-pulse',
            timeout: 'bg-orange-900/60 text-orange-300 border-orange-700'
        };
        const statusBadge = job.last_status 
            ? `<span class="px-2 py-0.5 rounded border text-[11px] font-semibold ${statusColors[job.last_status] || 'bg-slate-700 text-slate-300'}">${job.last_status.toUpperCase()}</span>`
            : '<span class="text-slate-500 text-xs">Never</span>';

        // Schedule formatting
        let schedText = '<span class="text-slate-400">Manual</span>';
        if (job.watch_folder || job.schedule_type === 'file_watch') {
            schedText = `
                <div class="text-cyan-300 font-medium flex items-center">
                    <i class="fa-solid fa-folder-open mr-1.5 text-cyan-400"></i> Watch: ${escapeHtml(job.watch_pattern || '*.*')}
                </div>
                <div class="text-[10px] text-slate-400 font-mono truncate max-w-[180px]" title="${escapeHtml(job.watch_folder || '')}">
                    ${escapeHtml(job.watch_folder || '')}
                </div>
            `;
        } else if (job.schedule_type === 'cron') {
            schedText = `<span class="text-indigo-300 font-mono">Cron: ${escapeHtml(job.schedule_value || '')}</span>`;
        } else if (job.schedule_type === 'interval') {
            const val = job.schedule_value || '';
            let label = `Every ${val}s`;
            if (val.endsWith('m')) label = `Every ${val.replace('m', '')} mins`;
            else if (val.endsWith('h')) label = `Every ${val.replace('h', '')} hours`;
            else if (val.endsWith('d')) label = `Every ${val.replace('d', '')} days`;
            schedText = `<span class="text-emerald-300 font-medium"><i class="fa-solid fa-repeat mr-1"></i> ${label}</span>`;
        }

        const nextRun = job.next_run_at 
            ? new Date(job.next_run_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })
            : (job.watch_folder ? '<span class="text-cyan-400 text-[11px]">On File Arrival</span>' : '-');

        return `
            <tr class="hover:bg-slate-750 transition ${job.is_enabled ? '' : 'opacity-60'}">
                <td class="px-5 py-3">
                    <div class="font-semibold text-slate-100 flex items-center space-x-2">
                        <span>${escapeHtml(job.name)}</span>
                        ${!job.is_enabled ? '<span class="text-[10px] bg-slate-700 text-slate-400 px-1.5 py-0.5 rounded">DISABLED</span>' : ''}
                    </div>
                    <div class="text-xs text-slate-400 truncate max-w-xs">${escapeHtml(job.description || (job.script_path || 'Inline code'))}</div>
                </td>
                <td class="px-5 py-3">
                    <span class="px-2 py-0.5 rounded border text-xs font-medium uppercase ${badgeClass}">
                        ${job.script_type}
                    </span>
                </td>
                <td class="px-5 py-3 text-xs text-slate-300">
                    ${schedText}
                </td>
                <td class="px-5 py-3 text-xs text-slate-400">
                    ${nextRun}
                </td>
                <td class="px-5 py-3">
                    ${statusBadge}
                </td>
                <td class="px-5 py-3 text-right space-x-1">
                    <button onclick="triggerJob(${job.id})" title="Run Now" class="p-1.5 rounded-lg bg-emerald-700/60 hover:bg-emerald-600 text-emerald-200 text-xs transition">
                        <i class="fa-solid fa-play"></i> Run
                    </button>
                    <button onclick="toggleJob(${job.id})" title="${job.is_enabled ? 'Disable' : 'Enable'}" class="p-1.5 rounded-lg bg-slate-700 hover:bg-slate-600 text-slate-300 text-xs transition">
                        <i class="fa-solid ${job.is_enabled ? 'fa-pause' : 'fa-check'}"></i>
                    </button>
                    <button onclick="editJob(${job.id})" title="Edit" class="p-1.5 rounded-lg bg-slate-700 hover:bg-slate-600 text-slate-300 text-xs transition">
                        <i class="fa-solid fa-pen-to-square"></i>
                    </button>
                    <button onclick="deleteJob(${job.id}, '${escapeHtml(job.name)}')" title="Delete" class="p-1.5 rounded-lg bg-rose-900/60 hover:bg-rose-700 text-rose-200 text-xs transition">
                        <i class="fa-solid fa-trash"></i>
                    </button>
                </td>
            </tr>
        `;
    }).join('');
}

function filterJobs() {
    const q = document.getElementById('job-search').value.toLowerCase();
    const filtered = allJobs.filter(j => 
        j.name.toLowerCase().includes(q) || 
        (j.description && j.description.toLowerCase().includes(q)) ||
        j.script_type.toLowerCase().includes(q)
    );
    renderJobsTable(filtered);
}

async function loadRuns(showLoading = true) {
    const tbody = document.getElementById('runs-table-body');
    const statusFilter = document.getElementById('run-status-filter').value;
    let url = '/api/runs?limit=50';
    if (statusFilter) url += `&status=${statusFilter}`;

    try {
        const res = await fetch(url);
        const runs = await res.json();

        if (!runs || runs.length === 0) {
            tbody.innerHTML = `<tr><td colspan="8" class="px-5 py-8 text-center text-slate-500">No execution logs recorded yet.</td></tr>`;
            return;
        }

        tbody.innerHTML = runs.map(run => {
            const statusColors = {
                success: 'bg-emerald-900/60 text-emerald-300 border-emerald-700',
                failed: 'bg-rose-900/60 text-rose-300 border-rose-700',
                running: 'bg-amber-900/60 text-amber-300 border-amber-700 animate-pulse',
                timeout: 'bg-orange-900/60 text-orange-300 border-orange-700'
            };
            const started = run.started_at ? new Date(run.started_at).toLocaleTimeString() : '-';
            const duration = run.duration_seconds !== null ? `${run.duration_seconds}s` : 'Running...';
            const exitCode = run.exit_code !== null ? run.exit_code : '-';

            let triggerDisplay = `<span class="uppercase text-[10px] text-slate-400">${escapeHtml(run.trigger_type)}</span>`;
            if (run.trigger_type === 'file_watch' && run.triggered_file) {
                const fname = run.triggered_file.split(/[\\/]/).pop();
                triggerDisplay = `
                    <span class="px-1.5 py-0.5 rounded bg-cyan-950 text-cyan-300 border border-cyan-800 text-[10px]" title="${escapeHtml(run.triggered_file)}">
                        <i class="fa-solid fa-file-arrow-up mr-1"></i> ${escapeHtml(fname)}
                    </span>
                `;
            }

            return `
                <tr class="hover:bg-slate-750 transition text-xs">
                    <td class="px-5 py-3 font-mono text-slate-400">#${run.id}</td>
                    <td class="px-5 py-3 font-semibold text-slate-200">Job #${run.job_id}</td>
                    <td class="px-5 py-3">${triggerDisplay}</td>
                    <td class="px-5 py-3">
                        <span class="px-2 py-0.5 rounded border text-[10px] font-semibold ${statusColors[run.status] || 'bg-slate-700 text-slate-300'}">
                            ${run.status.toUpperCase()}
                        </span>
                    </td>
                    <td class="px-5 py-3 text-slate-400">${started}</td>
                    <td class="px-5 py-3 text-slate-300 font-mono">${duration}</td>
                    <td class="px-5 py-3 font-mono ${run.exit_code === 0 ? 'text-emerald-400' : 'text-rose-400'}">${exitCode}</td>
                    <td class="px-5 py-3 text-right">
                        <button onclick="viewRunLog(${run.id})" class="px-2.5 py-1 rounded bg-slate-700 hover:bg-slate-600 text-indigo-300 text-xs transition">
                            <i class="fa-solid fa-terminal mr-1"></i> View Log
                        </button>
                    </td>
                </tr>
            `;
        }).join('');
    } catch (e) {
        console.error('Error loading runs:', e);
    }
}

async function triggerJob(jobId) {
    try {
        const res = await fetch(`/api/jobs/${jobId}/run`, { method: 'POST' });
        if (res.ok) {
            loadJobs(false);
            setTimeout(() => { loadJobs(false); loadRuns(false); checkStatus(); }, 1000);
        } else {
            alert('Failed to trigger job');
        }
    } catch (e) {
        alert('Error triggering job: ' + e);
    }
}

async function toggleJob(jobId) {
    try {
        await fetch(`/api/jobs/${jobId}/toggle`, { method: 'POST' });
        loadJobs(false);
        checkStatus();
    } catch (e) {
        console.error(e);
    }
}

async function deleteJob(jobId, name) {
    if (!confirm(`Are you sure you want to delete job "${name}"? This will also remove its execution logs.`)) {
        return;
    }
    try {
        await fetch(`/api/jobs/${jobId}`, { method: 'DELETE' });
        loadJobs();
        loadRuns();
        checkStatus();
    } catch (e) {
        alert('Error deleting job: ' + e);
    }
}

async function clearHistory() {
    if (!confirm('Are you sure you want to clear all execution history logs?')) return;
    try {
        await fetch('/api/runs/clear', { method: 'DELETE' });
        loadRuns();
        checkStatus();
    } catch (e) {
        alert('Error clearing logs: ' + e);
    }
}

async function viewRunLog(runId) {
    try {
        const res = await fetch(`/api/runs/${runId}`);
        const run = await res.json();

        document.getElementById('log-modal-title').textContent = `Run #${run.id} (Job #${run.job_id})`;
        const statusBadge = document.getElementById('log-modal-status');
        statusBadge.textContent = run.status.toUpperCase();
        statusBadge.className = `px-2 py-0.5 rounded text-xs font-semibold ${
            run.status === 'success' ? 'bg-emerald-900 text-emerald-300' : 'bg-rose-900 text-rose-300'
        }`;

        document.getElementById('log-started').textContent = run.started_at ? new Date(run.started_at).toLocaleString() : '-';
        document.getElementById('log-finished').textContent = run.finished_at ? new Date(run.finished_at).toLocaleString() : '-';
        document.getElementById('log-duration').textContent = run.duration_seconds !== null ? `${run.duration_seconds}s` : '-';
        document.getElementById('log-exit-code').textContent = run.exit_code !== null ? run.exit_code : '-';

        document.getElementById('log-stdout').textContent = run.stdout || '(No standard output)';
        
        const errContainer = document.getElementById('log-stderr-container');
        const errBlock = document.getElementById('log-stderr');
        let extraErrors = '';
        if (run.triggered_file) {
            extraErrors += `[Triggered File]: ${run.triggered_file}\n`;
        }
        if (run.error_message) {
            extraErrors += `[Error Message]: ${run.error_message}\n`;
        }
        if (run.stderr || extraErrors) {
            errContainer.classList.remove('hidden');
            errBlock.textContent = (extraErrors || '') + (run.stderr || '');
        } else {
            errContainer.classList.add('hidden');
        }

        document.getElementById('log-modal').classList.remove('hidden');
    } catch (e) {
        alert('Failed to load execution log: ' + e);
    }
}

function closeLogModal() {
    document.getElementById('log-modal').classList.add('hidden');
}

function switchTab(tab) {
    activeTab = tab;
    const jobsView = document.getElementById('view-jobs');
    const runsView = document.getElementById('view-runs');
    const helpView = document.getElementById('view-help');
    const tabJobsBtn = document.getElementById('tab-jobs-btn');
    const tabRunsBtn = document.getElementById('tab-runs-btn');
    const tabHelpBtn = document.getElementById('tab-help-btn');

    if (jobsView) jobsView.classList.add('hidden');
    if (runsView) runsView.classList.add('hidden');
    if (helpView) helpView.classList.add('hidden');

    if (tabJobsBtn) tabJobsBtn.className = 'pb-3 border-b-2 border-transparent text-slate-400 hover:text-slate-200 flex items-center';
    if (tabRunsBtn) tabRunsBtn.className = 'pb-3 border-b-2 border-transparent text-slate-400 hover:text-slate-200 flex items-center';
    if (tabHelpBtn) tabHelpBtn.className = 'pb-3 border-b-2 border-transparent text-slate-400 hover:text-slate-200 flex items-center';

    if (tab === 'jobs') {
        if (jobsView) jobsView.classList.remove('hidden');
        if (tabJobsBtn) tabJobsBtn.className = 'pb-3 border-b-2 border-indigo-500 text-indigo-400 flex items-center';
        loadJobs();
    } else if (tab === 'runs') {
        if (runsView) runsView.classList.remove('hidden');
        if (tabRunsBtn) tabRunsBtn.className = 'pb-3 border-b-2 border-indigo-500 text-indigo-400 flex items-center';
        loadRuns();
    } else if (tab === 'help') {
        if (helpView) helpView.classList.remove('hidden');
        if (tabHelpBtn) tabHelpBtn.className = 'pb-3 border-b-2 border-indigo-500 text-indigo-400 flex items-center';
        if (!currentVideoTutorial) {
            loadVideoTutorial('ps1_quickstart');
        }
    }
}

function openCreateModal() {
    document.getElementById('form-job-id').value = '';
    document.getElementById('modal-title').innerHTML = '<i class="fa-solid fa-circle-plus text-indigo-400 mr-2"></i> Create New Scheduled Job';
    document.getElementById('job-form').reset();
    document.getElementById('form-is-enabled').checked = true;
    document.getElementById('form-timeout').value = '3600';
    document.getElementById('form-retries').value = '0';
    document.getElementById('form-retry-delay').value = '10';
    document.getElementById('form-watch-folder').value = '';
    document.getElementById('form-watch-pattern').value = '*.*';
    document.getElementById('form-watch-action').value = 'none';
    document.getElementById('form-archive-folder').value = '';

    toggleScriptSource();
    toggleArchiveAction();
    updateSchedulePlaceholder();
    document.getElementById('job-modal').classList.remove('hidden');
}

function editJob(jobId) {
    const job = allJobs.find(j => j.id === jobId);
    if (!job) return;

    document.getElementById('form-job-id').value = job.id;
    document.getElementById('modal-title').innerHTML = `<i class="fa-solid fa-pen-to-square text-indigo-400 mr-2"></i> Edit Job: ${escapeHtml(job.name)}`;
    document.getElementById('form-name').value = job.name;
    document.getElementById('form-description').value = job.description || '';
    document.getElementById('form-script-type').value = job.script_type;

    if (job.script_content) {
        document.querySelector('input[name="script_source"][value="inline"]').checked = true;
        document.getElementById('form-script-content').value = job.script_content;
        document.getElementById('form-script-path').value = '';
    } else {
        document.querySelector('input[name="script_source"][value="file"]').checked = true;
        document.getElementById('form-script-path').value = job.script_path || '';
        document.getElementById('form-script-content').value = '';
    }
    toggleScriptSource();

    document.getElementById('form-arguments').value = job.arguments || '';
    document.getElementById('form-working-dir').value = job.working_dir || '';

    // Determine UI select for schedule_type
    const val = job.schedule_value || '';
    if (job.watch_folder || job.schedule_type === 'file_watch') {
        document.getElementById('form-schedule-type').value = 'file_watch';
        document.getElementById('form-schedule-value').value = '';
    } else if (job.schedule_type === 'interval') {
        if (val.endsWith('m')) {
            document.getElementById('form-schedule-type').value = 'interval_mins';
            document.getElementById('form-schedule-value').value = val.replace('m', '');
        } else if (val.endsWith('h')) {
            document.getElementById('form-schedule-type').value = 'interval_hours';
            document.getElementById('form-schedule-value').value = val.replace('h', '');
        } else {
            document.getElementById('form-schedule-type').value = 'interval';
            document.getElementById('form-schedule-value').value = val;
        }
    } else {
        document.getElementById('form-schedule-type').value = job.schedule_type;
        document.getElementById('form-schedule-value').value = val;
    }

    document.getElementById('form-watch-folder').value = job.watch_folder || '';
    document.getElementById('form-watch-pattern').value = job.watch_pattern || '*.*';
    document.getElementById('form-watch-action').value = job.watch_action || 'none';
    document.getElementById('form-archive-folder').value = job.archive_folder || '';

    document.getElementById('form-timeout').value = job.timeout_seconds;
    document.getElementById('form-retries').value = job.max_retries;
    document.getElementById('form-retry-delay').value = job.retry_delay_seconds;
    document.getElementById('form-is-enabled').checked = job.is_enabled;

    toggleArchiveAction();
    updateSchedulePlaceholder();
    document.getElementById('job-modal').classList.remove('hidden');
}

function closeModal() {
    document.getElementById('job-modal').classList.add('hidden');
}

function toggleScriptSource() {
    const source = document.querySelector('input[name="script_source"]:checked').value;
    const fileBlock = document.getElementById('source-file-block');
    const inlineBlock = document.getElementById('source-inline-block');

    if (source === 'file') {
        fileBlock.classList.remove('hidden');
        inlineBlock.classList.add('hidden');
    } else {
        fileBlock.classList.add('hidden');
        inlineBlock.classList.remove('hidden');
    }
}

function toggleArchiveAction() {
    const action = document.getElementById('form-watch-action').value;
    const container = document.getElementById('archive-folder-container');
    if (action === 'archive') {
        container.classList.remove('hidden');
    } else {
        container.classList.add('hidden');
    }
}

function updateScriptSourceLabels() {
    const type = document.getElementById('form-script-type').value;
    const pathInput = document.getElementById('form-script-path');
    if (type === 'powershell') pathInput.placeholder = 'e.g. sample_powershell.ps1';
    else if (type === 'batch') pathInput.placeholder = 'e.g. sample_batch.bat';
    else if (type === 'python') pathInput.placeholder = 'e.g. sample_python.py';
    else pathInput.placeholder = 'e.g. script.sh';
}

function updateSchedulePlaceholder() {
    const type = document.getElementById('form-schedule-type').value;
    const valContainer = document.getElementById('schedule-value-container');
    const valInput = document.getElementById('form-schedule-value');
    const label = document.getElementById('schedule-value-label');
    const help = document.getElementById('schedule-help-text');
    const fileWatchBlock = document.getElementById('file-watch-block');

    if (type === 'interval_mins') {
        valContainer.classList.remove('hidden');
        label.textContent = 'Repeat Every (Minutes) *';
        valInput.placeholder = 'e.g. 15 (runs every 15 minutes)';
        help.innerHTML = 'Runs automatically every <span class="text-indigo-400">X minutes</span>.';
        fileWatchBlock.classList.add('hidden');
    } else if (type === 'interval_hours') {
        valContainer.classList.remove('hidden');
        label.textContent = 'Repeat Every (Hours) *';
        valInput.placeholder = 'e.g. 2 (runs every 2 hours)';
        help.innerHTML = 'Runs automatically every <span class="text-indigo-400">X hours</span>.';
        fileWatchBlock.classList.add('hidden');
    } else if (type === 'cron') {
        valContainer.classList.remove('hidden');
        label.textContent = 'Cron Expression *';
        valInput.placeholder = 'e.g. */10 * * * * or 0 8 * * 1-5';
        help.innerHTML = 'Standard 5-part cron syntax (<span class="text-indigo-400">min hour day month weekday</span>).';
        fileWatchBlock.classList.add('hidden');
    } else if (type === 'interval') {
        valContainer.classList.remove('hidden');
        label.textContent = 'Interval (Seconds) *';
        valInput.placeholder = 'e.g. 300';
        help.innerHTML = 'Runs automatically every <span class="text-indigo-400">N seconds</span>.';
        fileWatchBlock.classList.add('hidden');
    } else if (type === 'file_watch') {
        valContainer.classList.add('hidden');
        help.innerHTML = 'Triggers immediately whenever a matching file is created/dropped in the watched folder.';
        fileWatchBlock.classList.remove('hidden');
    } else {
        // manual
        valContainer.classList.add('hidden');
        help.innerHTML = 'Manual trigger only. Will not run on a timer.';
        fileWatchBlock.classList.add('hidden');
    }
}

async function handleFormSubmit(e) {
    e.preventDefault();
    const jobId = document.getElementById('form-job-id').value;
    const source = document.querySelector('input[name="script_source"]:checked').value;
    const uiType = document.getElementById('form-schedule-type').value;
    const rawVal = document.getElementById('form-schedule-value').value.trim();

    let backendSchedType = uiType;
    let backendSchedVal = rawVal;

    if (uiType === 'interval_mins') {
        backendSchedType = 'interval';
        backendSchedVal = rawVal ? `${rawVal}m` : null;
    } else if (uiType === 'interval_hours') {
        backendSchedType = 'interval';
        backendSchedVal = rawVal ? `${rawVal}h` : null;
    } else if (uiType === 'file_watch') {
        backendSchedType = 'file_watch';
        backendSchedVal = null;
    }

    const payload = {
        name: document.getElementById('form-name').value.trim(),
        description: document.getElementById('form-description').value.trim() || null,
        script_type: document.getElementById('form-script-type').value,
        script_path: source === 'file' ? document.getElementById('form-script-path').value.trim() || null : null,
        script_content: source === 'inline' ? document.getElementById('form-script-content').value : null,
        arguments: document.getElementById('form-arguments').value.trim() || null,
        working_dir: document.getElementById('form-working-dir').value.trim() || null,
        schedule_type: backendSchedType,
        schedule_value: backendSchedVal,
        watch_folder: (uiType === 'file_watch' || document.getElementById('form-watch-folder').value.trim()) 
            ? document.getElementById('form-watch-folder').value.trim() || null : null,
        watch_pattern: document.getElementById('form-watch-pattern').value.trim() || '*.*',
        watch_action: document.getElementById('form-watch-action').value || 'none',
        archive_folder: document.getElementById('form-archive-folder').value.trim() || null,
        timeout_seconds: parseInt(document.getElementById('form-timeout').value) || 3600,
        max_retries: parseInt(document.getElementById('form-retries').value) || 0,
        retry_delay_seconds: parseInt(document.getElementById('form-retry-delay').value) || 10,
        is_enabled: document.getElementById('form-is-enabled').checked
    };

    if (source === 'file' && !payload.script_path) {
        alert('Please specify a script path.');
        return;
    }
    if (source === 'inline' && !payload.script_content) {
        alert('Please enter script code.');
        return;
    }
    if (uiType === 'file_watch' && !payload.watch_folder) {
        alert('Please specify a Watch Folder Path for the File Trigger.');
        return;
    }

    try {
        let res;
        if (jobId) {
            res = await fetch(`/api/jobs/${jobId}`, {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });
        } else {
            res = await fetch('/api/jobs', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });
        }

        if (!res.ok) {
            const err = await res.json();
            alert('Error: ' + (err.detail || JSON.stringify(err)));
            return;
        }

        closeModal();
        loadJobs();
        checkStatus();
    } catch (e) {
        alert('Request failed: ' + e);
    }
}

function escapeHtml(text) {
    if (!text) return '';
    const map = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;' };
    return text.toString().replace(/[&<>"']/g, m => map[m]);
}

// =============================================================================
// INTERACTIVE HOW-TO VIDEO WALKTHROUGHS ENGINE (WITH AUDIO & VOICE NARRATION)
// =============================================================================
let currentVideoTutorial = null;
let isVideoPlaying = false;
let videoCurrentTime = 0;
let videoPlaybackSpeed = 1.0;
let videoTimerInterval = null;
let isVideoSoundEnabled = true;
let lastAnnouncedStep = null;

// Voiceover Audio Narration & Synthesizer
function playStepTransitionSound() {
    if (!isVideoSoundEnabled) return;
    try {
        const AudioContext = window.AudioContext || window.webkitAudioContext;
        if (!AudioContext) return;
        const ctx = new AudioContext();
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = 'sine';
        osc.frequency.setValueAtTime(587.33, ctx.currentTime); // D5
        osc.frequency.exponentialRampToValueAtTime(880, ctx.currentTime + 0.15); // A5
        gain.gain.setValueAtTime(0.08, ctx.currentTime);
        gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.25);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start();
        osc.stop(ctx.currentTime + 0.25);
    } catch (e) {
        // AudioContext may require user gesture on first interaction
    }
}

function speakNarration(text) {
    if (!isVideoSoundEnabled) return;
    if (!('speechSynthesis' in window)) return;
    try {
        window.speechSynthesis.cancel();
        const utterance = new SpeechSynthesisUtterance(text);
        utterance.rate = Math.max(0.85, Math.min(1.4, videoPlaybackSpeed * 0.95));
        utterance.pitch = 1.0;
        const voices = window.speechSynthesis.getVoices();
        const preferredVoice = voices.find(v => v.lang.startsWith('en') && (v.name.includes('Natural') || v.name.includes('Google') || v.name.includes('David') || v.name.includes('Zira') || v.name.includes('Samantha')));
        if (preferredVoice) utterance.voice = preferredVoice;
        window.speechSynthesis.speak(utterance);
    } catch (e) {
        console.warn('Speech synthesis notice:', e);
    }
}

function toggleVideoSound() {
    isVideoSoundEnabled = !isVideoSoundEnabled;
    const btn = document.getElementById('vid-sound-btn');
    const status = document.getElementById('video-sound-status');
    if (btn) {
        btn.innerHTML = isVideoSoundEnabled ? '<i class="fa-solid fa-volume-high"></i>' : '<i class="fa-solid fa-volume-xmark"></i>';
        btn.className = isVideoSoundEnabled 
            ? 'p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-emerald-400 w-8 h-8 flex items-center justify-center transition'
            : 'p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-500 w-8 h-8 flex items-center justify-center transition';
    }
    if (status) {
        status.innerHTML = isVideoSoundEnabled 
            ? '<i class="fa-solid fa-headphones mr-1"></i>Voice Narration ON' 
            : '<i class="fa-solid fa-volume-xmark mr-1"></i>Voice Narration MUTED';
        status.className = isVideoSoundEnabled ? 'text-[11px] text-emerald-400 hidden sm:inline' : 'text-[11px] text-slate-500 hidden sm:inline';
    }
    if (!isVideoSoundEnabled && ('speechSynthesis' in window)) {
        window.speechSynthesis.cancel();
    } else if (isVideoSoundEnabled && isVideoPlaying && currentVideoTutorial) {
        const activeStep = currentVideoTutorial.steps.find(
            s => videoCurrentTime >= s.timeRange[0] && videoCurrentTime <= s.timeRange[1]
        ) || currentVideoTutorial.steps[0];
        speakNarration(`${activeStep.heading}. ${activeStep.description}`);
    }
}

const videoTutorials = {
    ps1_quickstart: {
        id: 'ps1_quickstart',
        title: 'Video 1: Creating & Running Your First PowerShell Job',
        duration: 90,
        badgeColor: 'bg-indigo-900 text-indigo-300',
        steps: [
            {
                step: 1,
                timeRange: [0, 22],
                heading: 'Step 1: Open Modal & Enter Script Configuration',
                description: 'Click "+ New Job" in the header. Enter a unique Job Name such as "daily-customer-sync" and select Script Type "PowerShell (.ps1)".',
                uiHighlight: 'Modal Form: Job Name & Script Type',
                screenContent: `
                    <div class="w-full max-w-lg bg-slate-900 border border-indigo-500/80 rounded-xl p-4 text-left shadow-2xl space-y-3">
                        <div class="flex items-center justify-between text-xs font-semibold text-indigo-400 border-b border-slate-800 pb-2">
                            <span><i class="fa-solid fa-pen-to-square mr-1"></i> Form Input Simulation</span>
                            <span class="animate-pulse text-emerald-400">● Typing...</span>
                        </div>
                        <div class="space-y-2 text-xs">
                            <div>
                                <span class="text-slate-400">Job Name:</span>
                                <div class="bg-black/80 px-2.5 py-1.5 rounded border border-indigo-500 text-white font-mono">daily-customer-sync</div>
                            </div>
                            <div>
                                <span class="text-slate-400">Script Type:</span>
                                <div class="bg-black/80 px-2.5 py-1.5 rounded border border-slate-700 text-indigo-300 font-mono">PowerShell (.ps1)</div>
                            </div>
                        </div>
                    </div>
                `
            },
            {
                step: 2,
                timeRange: [22, 45],
                heading: 'Step 2: Point to Script & Set Command-Line Parameters',
                description: 'Specify the relative path to your script (e.g. sample_powershell.ps1) and add parameters like -Environment Production -Verbose.',
                uiHighlight: 'Modal Form: Script Path & Parameters',
                screenContent: `
                    <div class="w-full max-w-lg bg-slate-900 border border-slate-700 rounded-xl p-4 text-left shadow-2xl space-y-3">
                        <div class="text-xs font-semibold text-indigo-300 border-b border-slate-800 pb-2">
                            <i class="fa-solid fa-file-code mr-1"></i> Script Path &amp; Arguments Configured
                        </div>
                        <div class="space-y-2 text-xs">
                            <div>
                                <span class="text-slate-400">Script Path:</span>
                                <div class="bg-black/80 px-2.5 py-1.5 rounded border border-slate-700 text-emerald-400 font-mono">sample_powershell.ps1</div>
                            </div>
                            <div>
                                <span class="text-slate-400">Arguments:</span>
                                <div class="bg-black/80 px-2.5 py-1.5 rounded border border-slate-700 text-amber-300 font-mono">-Environment Production -Iterations 5</div>
                            </div>
                        </div>
                    </div>
                `
            },
            {
                step: 3,
                timeRange: [45, 68],
                heading: 'Step 3: Save Job & Trigger Instant Execution ("Run Now")',
                description: 'Click "Save Job" to commit to the database. Then click the green "Run Now" button on the job card to launch execution asynchronously.',
                uiHighlight: 'Dashboard: Trigger Run Now',
                screenContent: `
                    <div class="w-full max-w-lg bg-slate-900 border border-emerald-500/80 rounded-xl p-4 text-left shadow-2xl space-y-3">
                        <div class="flex items-center justify-between text-xs font-semibold text-emerald-400 border-b border-slate-800 pb-2">
                            <span><i class="fa-solid fa-play mr-1"></i> Job Triggered</span>
                            <span class="px-2 py-0.5 rounded bg-emerald-950 text-emerald-300 border border-emerald-800 text-[10px]">Status: RUNNING</span>
                        </div>
                        <div class="text-xs text-slate-300">
                            Subprocess spawned asynchronously via <code>powershell.exe -ExecutionPolicy Bypass -File sample_powershell.ps1 -Environment Production</code>
                        </div>
                    </div>
                `
            },
            {
                step: 4,
                timeRange: [68, 90],
                heading: 'Step 4: Real-time Terminal Log Inspection',
                description: 'View the completed run in Execution History with duration, Exit Code 0, and inspect real-time stdout and stderr streams.',
                uiHighlight: 'Terminal Viewer: Stdout & Exit Code 0',
                screenContent: `
                    <div class="w-full max-w-lg bg-black/90 border border-slate-700 rounded-xl p-3 text-left font-mono text-[11px] shadow-2xl space-y-1">
                        <div class="flex items-center justify-between text-[10px] text-slate-400 border-b border-slate-800 pb-1 mb-1">
                            <span class="text-emerald-400">✓ Run #101 Finished in 2.3s</span>
                            <span class="text-emerald-400 font-bold">EXIT CODE: 0</span>
                        </div>
                        <div class="text-emerald-400">==========================================</div>
                        <div class="text-slate-300">   PowerShell Job Execution Started       </div>
                        <div class="text-slate-400">Environment : Production</div>
                        <div class="text-slate-400">Host OS     : Windows Server 2022</div>
                        <div class="text-emerald-300">Job processing completed successfully.</div>
                        <div class="text-emerald-400">==========================================</div>
                    </div>
                `
            }
        ]
    },
    interval_scheduling: {
        id: 'interval_scheduling',
        title: 'Video 2: Scheduling Recurring Jobs (Minutes, Hours & Cron)',
        duration: 105,
        badgeColor: 'bg-emerald-900 text-emerald-300',
        steps: [
            {
                step: 1,
                timeRange: [0, 26],
                heading: 'Step 1: Choose "Repeat Every X Minutes" (e.g. 15 Mins)',
                description: 'In the Trigger Type dropdown, select "Repeat Every X Minutes" and type "15". No complicated cron math required!',
                uiHighlight: 'Interval Minutes Input: 15',
                screenContent: `
                    <div class="w-full max-w-lg bg-slate-900 border border-emerald-500 rounded-xl p-4 text-left shadow-2xl space-y-3">
                        <div class="text-xs font-semibold text-emerald-400 border-b border-slate-800 pb-2">
                            <i class="fa-solid fa-clock mr-1"></i> Interval Mode Selected
                        </div>
                        <div class="space-y-2 text-xs">
                            <div class="text-slate-400">Trigger Type: <span class="text-white font-semibold">Repeat Every X Minutes</span></div>
                            <div class="text-slate-400">Repeat Value: <span class="text-amber-300 font-mono font-bold">15</span></div>
                            <div class="text-[11px] text-slate-400">Next run automatically calculated as: <code>now + 15 minutes</code></div>
                        </div>
                    </div>
                `
            },
            {
                step: 2,
                timeRange: [26, 52],
                heading: 'Step 2: Hourly Intervals (e.g. Every 2 Hours)',
                description: 'Need maintenance every 2 hours? Select "Repeat Every X Hours" and enter "2". The engine recalculates accurately after each run.',
                uiHighlight: 'Interval Hours Input: 2',
                screenContent: `
                    <div class="w-full max-w-lg bg-slate-900 border border-slate-700 rounded-xl p-4 text-left shadow-2xl space-y-3">
                        <div class="text-xs font-semibold text-cyan-400 border-b border-slate-800 pb-2">
                            <i class="fa-solid fa-hourglass-half mr-1"></i> Hourly Interval Simulation
                        </div>
                        <div class="space-y-2 text-xs">
                            <div class="text-slate-400">Interval Setting: <span class="text-white font-mono">2h</span></div>
                            <div class="text-slate-400">Calculated Next Run: <span class="text-emerald-400 font-mono">Today at 18:27:00</span></div>
                        </div>
                    </div>
                `
            },
            {
                step: 3,
                timeRange: [52, 78],
                heading: 'Step 3: Advanced Scheduling with Cron Expressions',
                description: 'For specific calendar schedules (e.g. Weekdays at 8:00 AM), switch to Cron Mode and enter "0 8 * * 1-5".',
                uiHighlight: 'Cron Syntax: 0 8 * * 1-5',
                screenContent: `
                    <div class="w-full max-w-lg bg-slate-900 border border-indigo-500 rounded-xl p-4 text-left shadow-2xl space-y-3">
                        <div class="text-xs font-semibold text-indigo-400 border-b border-slate-800 pb-2">
                            <i class="fa-solid fa-calendar-days mr-1"></i> Cron Evaluation
                        </div>
                        <div class="space-y-2 text-xs">
                            <div class="text-slate-400">Expression: <code class="text-amber-300 font-bold">0 8 * * 1-5</code></div>
                            <div class="text-slate-300">Human Translation: <span class="text-emerald-400">"Every weekday (Mon-Fri) at 8:00 AM"</span></div>
                        </div>
                    </div>
                `
            },
            {
                step: 4,
                timeRange: [78, 105],
                heading: 'Step 4: Continuous Automatic Engine Dispatch',
                description: 'The background worker loop checks timestamps every 5 seconds. When due, jobs execute automatically without manual intervention.',
                uiHighlight: 'Engine: Automatic Execution Cycle',
                screenContent: `
                    <div class="w-full max-w-lg bg-slate-900 border border-slate-700 rounded-xl p-4 text-left shadow-2xl space-y-2">
                        <div class="text-xs font-semibold text-emerald-400 flex items-center justify-between">
                            <span><i class="fa-solid fa-circle-check mr-1"></i> Automated Trigger Fired</span>
                            <span class="text-[10px] text-slate-400">Loop Tick: OK</span>
                        </div>
                        <div class="text-xs text-slate-300">Job executed on schedule. New next_run_at scheduled automatically!</div>
                    </div>
                `
            }
        ]
    },
    file_triggers: {
        id: 'file_triggers',
        title: 'Video 3: Setting Up File Arrival Triggers & Auto-Archiving',
        duration: 120,
        badgeColor: 'bg-amber-900 text-amber-300',
        steps: [
            {
                step: 1,
                timeRange: [0, 30],
                heading: 'Step 1: Configure Watch Folder & File Pattern',
                description: 'Select Trigger Type "File Arrival Trigger". Enter the target directory (e.g. C:\\neldevsrc\\incoming) and pattern (e.g. *.csv).',
                uiHighlight: 'File Trigger: Watch Directory & *.csv',
                screenContent: `
                    <div class="w-full max-w-lg bg-slate-900 border border-amber-500 rounded-xl p-4 text-left shadow-2xl space-y-3">
                        <div class="text-xs font-semibold text-amber-400 border-b border-slate-800 pb-2">
                            <i class="fa-solid fa-folder-tree mr-1"></i> Watch Folder Setup
                        </div>
                        <div class="space-y-2 text-xs">
                            <div class="text-slate-400">Watch Folder: <code class="text-white">C:\\neldevsrc\\incoming</code></div>
                            <div class="text-slate-400">Pattern Filter: <code class="text-amber-300">*.csv</code></div>
                        </div>
                    </div>
                `
            },
            {
                step: 2,
                timeRange: [30, 60],
                heading: 'Step 2: Choose Post-Processing Action ("Archive")',
                description: 'Select "Move to Archive Folder" and designate your archive destination (e.g. C:\\neldevsrc\\archive). Processed files are moved automatically.',
                uiHighlight: 'Post Action: Move to Archive',
                screenContent: `
                    <div class="w-full max-w-lg bg-slate-900 border border-slate-700 rounded-xl p-4 text-left shadow-2xl space-y-3">
                        <div class="text-xs font-semibold text-emerald-400 border-b border-slate-800 pb-2">
                            <i class="fa-solid fa-box-archive mr-1"></i> Archival Policy
                        </div>
                        <div class="space-y-2 text-xs">
                            <div class="text-slate-400">Action: <span class="text-emerald-300 font-semibold">Move to Archive Folder</span></div>
                            <div class="text-slate-400">Archive Dir: <code class="text-white">C:\\neldevsrc\\archive</code></div>
                        </div>
                    </div>
                `
            },
            {
                step: 3,
                timeRange: [60, 90],
                heading: 'Step 3: Incoming File Detection & Lock Stability Check',
                description: 'When "customers_20261202.csv" lands in the folder, the scheduler validates file copy completion before triggering the script.',
                uiHighlight: 'Engine: Safe File Lock Check Passed',
                screenContent: `
                    <div class="w-full max-w-lg bg-slate-900 border border-indigo-500 rounded-xl p-4 text-left shadow-2xl space-y-3">
                        <div class="flex items-center justify-between text-xs font-semibold text-indigo-400 border-b border-slate-800 pb-2">
                            <span><i class="fa-solid fa-file-arrow-up mr-1"></i> File Arrival Detected</span>
                            <span class="text-emerald-400 text-[10px]">Lock Check: READY</span>
                        </div>
                        <div class="text-xs text-slate-300">
                            Injected variables: <code>$env:TRIGGER_FILE_PATH = "C:\\...\\customers_20261202.csv"</code>
                        </div>
                    </div>
                `
            },
            {
                step: 4,
                timeRange: [90, 120],
                heading: 'Step 4: Automated Archival on Exit Code 0',
                description: 'Upon successful script completion, the file is automatically moved to the archive folder. The run log links the exact file processed.',
                uiHighlight: 'File Relocated: Archive Folder',
                screenContent: `
                    <div class="w-full max-w-lg bg-black/90 border border-emerald-500 rounded-xl p-3 text-left font-mono text-[11px] shadow-2xl space-y-1">
                        <div class="text-emerald-400">✓ File Processed Successfully</div>
                        <div class="text-slate-400">Source File : C:\\neldevsrc\\incoming\\customers_20261202.csv</div>
                        <div class="text-cyan-300">Moved To    : C:\\neldevsrc\\archive\\customers_20261202.csv</div>
                        <div class="text-emerald-300">Completed without collision. Ready for next drop.</div>
                    </div>
                `
            }
        ]
    },
    log_diagnostics: {
        id: 'log_diagnostics',
        title: 'Video 4: Live Terminal Logs & Error Troubleshooting',
        duration: 80,
        badgeColor: 'bg-cyan-900 text-cyan-300',
        steps: [
            {
                step: 1,
                timeRange: [0, 20],
                heading: 'Step 1: Identify Failed Runs in Execution History',
                description: 'Failed runs are highlighted with red badges and their exact non-zero exit codes (e.g. Exit Code 42).',
                uiHighlight: 'Runs Table: Status FAILED (Exit Code 42)',
                screenContent: `
                    <div class="w-full max-w-lg bg-slate-900 border border-rose-500 rounded-xl p-4 text-left shadow-2xl space-y-2">
                        <div class="flex items-center justify-between text-xs font-semibold text-rose-400">
                            <span><i class="fa-solid fa-triangle-exclamation mr-1"></i> Job Failure Trapped</span>
                            <span class="px-2 py-0.5 rounded bg-rose-950 text-rose-300 border border-rose-800 text-[10px]">FAILED</span>
                        </div>
                        <div class="text-xs text-slate-300">Exit Code: <span class="text-rose-400 font-bold">42</span> | Duration: 1.2s</div>
                    </div>
                `
            },
            {
                step: 2,
                timeRange: [20, 40],
                heading: 'Step 2: Open Console Terminal Viewer',
                description: 'Click "View Log" to open the dark terminal viewer showing full standard output and standard error streams.',
                uiHighlight: 'Terminal Modal: Stderr Stream',
                screenContent: `
                    <div class="w-full max-w-lg bg-black/90 border border-rose-600 rounded-xl p-3 text-left font-mono text-[11px] shadow-2xl space-y-1">
                        <div class="text-rose-400 uppercase font-bold text-[10px]">STANDARD ERROR (STDERR):</div>
                        <div class="text-rose-300">Write-Error: Intentional simulated failure for test</div>
                        <div class="text-slate-500">at &lt;ScriptBlock&gt;, C:\\...\\error_test.ps1: line 1</div>
                    </div>
                `
            },
            {
                step: 3,
                timeRange: [40, 60],
                heading: 'Step 3: Diagnosing Timeouts & Runaway Processes',
                description: 'If a script hangs or exceeds its configured timeout_seconds, the engine executes Windows taskkill /F /T and logs status "timeout".',
                uiHighlight: 'Timeout Trapping: Exit Code -1',
                screenContent: `
                    <div class="w-full max-w-lg bg-slate-900 border border-amber-500 rounded-xl p-4 text-left shadow-2xl space-y-2">
                        <div class="text-xs font-semibold text-amber-400">Timeout Limit Reached</div>
                        <div class="text-xs text-slate-300">Error: Job timed out after 30 seconds. Process tree terminated cleanly.</div>
                    </div>
                `
            },
            {
                step: 4,
                timeRange: [60, 80],
                heading: 'Step 4: Instant Edit & Re-Verification',
                description: 'Click the edit icon on the job, fix the script or argument error, and trigger "Run Now" to verify resolution.',
                uiHighlight: 'Resolved: Re-run Succeeded',
                screenContent: `
                    <div class="w-full max-w-lg bg-slate-900 border border-emerald-500 rounded-xl p-4 text-left shadow-2xl space-y-2">
                        <div class="text-xs font-semibold text-emerald-400">✓ Re-run Verified</div>
                        <div class="text-xs text-slate-300">Status: SUCCESS | Exit Code: 0 | Duration: 2.1s</div>
                    </div>
                `
            }
        ]
    },
    gcp_deploy: {
        id: 'gcp_deploy',
        title: 'Video 5: Deploying to Google Cloud (GCP Cloud Run & Cloud SQL)',
        duration: 120,
        badgeColor: 'bg-blue-900 text-blue-300',
        steps: [
            {
                step: 1,
                timeRange: [0, 30],
                heading: 'Step 1: Verify GCP Prerequisites & Enable APIs',
                description: 'Ensure you have an active GCP Billing Project and Google Cloud SDK installed. Enable Cloud Run, Cloud SQL Admin, and Artifact Registry APIs.',
                uiHighlight: 'gcloud CLI: API Enablement',
                screenContent: `
                    <div class="w-full max-w-lg bg-slate-900 border border-blue-500 rounded-xl p-4 text-left shadow-2xl space-y-3">
                        <div class="flex items-center justify-between text-xs font-semibold text-blue-400 border-b border-slate-800 pb-2">
                            <span><i class="fa-brands fa-google mr-1"></i> GCP Prerequisites &amp; APIs</span>
                            <span class="text-emerald-400 text-[10px]">API Status: ENABLED</span>
                        </div>
                        <div class="bg-black/90 p-2.5 rounded border border-slate-700 font-mono text-[11px] text-slate-300 space-y-1">
                            <div class="text-slate-500"># Authenticate gcloud CLI</div>
                            <div class="text-blue-300">gcloud auth login</div>
                            <div class="text-blue-300">gcloud config set project company-prod-123</div>
                            <div class="text-slate-500 pt-1"># Enable Serverless &amp; Database APIs</div>
                            <div class="text-emerald-400">gcloud services enable run.googleapis.com sqladmin.googleapis.com artifactregistry.googleapis.com cloudbuild.googleapis.com</div>
                        </div>
                    </div>
                `
            },
            {
                step: 2,
                timeRange: [30, 60],
                heading: 'Step 2: Create Cloud SQL PostgreSQL 16 Instance',
                description: 'Provision a managed PostgreSQL 16 database. Create the scheduler_db database and application credentials.',
                uiHighlight: 'Cloud SQL: Managed PostgreSQL 16',
                screenContent: `
                    <div class="w-full max-w-lg bg-slate-900 border border-slate-700 rounded-xl p-4 text-left shadow-2xl space-y-3">
                        <div class="text-xs font-semibold text-cyan-400 border-b border-slate-800 pb-2">
                            <i class="fa-solid fa-database mr-1"></i> Cloud SQL Instance Provisioned
                        </div>
                        <div class="bg-black/90 p-2.5 rounded border border-slate-700 font-mono text-[11px] text-slate-300 space-y-1">
                            <div class="text-slate-400">gcloud sql instances create scheduler-db --database-version=POSTGRES_16 --tier=db-custom-2-7680 --region=us-central1</div>
                            <div class="text-slate-400">gcloud sql databases create scheduler_db --instance=scheduler-db</div>
                            <div class="text-emerald-400">✓ Connection Name: company-prod-123:us-central1:scheduler-db</div>
                        </div>
                    </div>
                `
            },
            {
                step: 3,
                timeRange: [60, 90],
                heading: 'Step 3: Build Container via Google Cloud Build',
                description: 'Build the container image using the included Dockerfile containing Python 3.13 and official Microsoft PowerShell Core (pwsh).',
                uiHighlight: 'Cloud Build: Multi-Stage Container Image',
                screenContent: `
                    <div class="w-full max-w-lg bg-slate-900 border border-indigo-500 rounded-xl p-4 text-left shadow-2xl space-y-3">
                        <div class="text-xs font-semibold text-indigo-400 border-b border-slate-800 pb-2">
                            <i class="fa-solid fa-cube mr-1"></i> Container Build &amp; Artifact Registry Push
                        </div>
                        <div class="bg-black/90 p-2.5 rounded border border-slate-700 font-mono text-[11px] text-slate-300 space-y-1">
                            <div class="text-slate-400">gcloud builds submit --tag us-central1-docker.pkg.dev/company-prod-123/repo/scheduler:latest -f gcp/Dockerfile .</div>
                            <div class="text-emerald-400">Step #1: Python 3.13 + PowerShell pwsh installed</div>
                            <div class="text-emerald-400">Step #2: Requirements installed &amp; image tagged</div>
                            <div class="text-cyan-300">SUCCESS: Image pushed to Artifact Registry</div>
                        </div>
                    </div>
                `
            },
            {
                step: 4,
                timeRange: [90, 120],
                heading: 'Step 4: Deploy to Cloud Run with Min-Instances=1',
                description: 'Deploy the service with automatic Cloud SQL proxy attachment and min-instances=1 to ensure continuous cron execution.',
                uiHighlight: 'Cloud Run: Service Live with HTTPS',
                screenContent: `
                    <div class="w-full max-w-lg bg-black/90 border border-emerald-500 rounded-xl p-3 text-left font-mono text-[11px] shadow-2xl space-y-2">
                        <div class="flex items-center justify-between text-emerald-400 border-b border-slate-800 pb-1">
                            <span>✓ Cloud Run Service Deployed</span>
                            <span class="text-slate-400">Port: 8080</span>
                        </div>
                        <div class="text-slate-300">Service URL: <span class="text-cyan-300 underline">https://jobscheduler-app-xyz-uc.a.run.app</span></div>
                        <div class="text-slate-400">Cloud SQL Proxy: <span class="text-emerald-400">Connected (/cloudsql/company-prod-123:us-central1:scheduler-db)</span></div>
                        <div class="text-emerald-300">Continuous background scheduler loop is ACTIVE.</div>
                    </div>
                `
            }
        ]
    },
    aws_deploy: {
        id: 'aws_deploy',
        title: 'Video 6: Deploying to Amazon Web Services (AWS ECS & RDS)',
        duration: 120,
        badgeColor: 'bg-amber-900 text-amber-300',
        steps: [
            {
                step: 1,
                timeRange: [0, 30],
                heading: 'Step 1: Verify AWS Prerequisites & ECR Repository',
                description: 'Ensure AWS CLI v2 is authenticated with IAM permissions for ECS, ECR, and RDS. Create your private ECR container repository.',
                uiHighlight: 'AWS CLI: Authentication & ECR Setup',
                screenContent: `
                    <div class="w-full max-w-lg bg-slate-900 border border-amber-500 rounded-xl p-4 text-left shadow-2xl space-y-3">
                        <div class="flex items-center justify-between text-xs font-semibold text-amber-400 border-b border-slate-800 pb-2">
                            <span><i class="fa-brands fa-aws mr-1"></i> AWS Prerequisites &amp; ECR Registry</span>
                            <span class="text-emerald-400 text-[10px]">Auth: OK</span>
                        </div>
                        <div class="bg-black/90 p-2.5 rounded border border-slate-700 font-mono text-[11px] text-slate-300 space-y-1">
                            <div class="text-slate-500"># Verify AWS CLI Identity</div>
                            <div class="text-amber-300">aws sts get-caller-identity</div>
                            <div class="text-slate-500 pt-1"># Create Private ECR Repository</div>
                            <div class="text-amber-300">aws ecr create-repository --repository-name jobscheduler --region us-east-1</div>
                            <div class="text-emerald-400">✓ ECR URI: 123456789012.dkr.ecr.us-east-1.amazonaws.com/jobscheduler</div>
                        </div>
                    </div>
                `
            },
            {
                step: 2,
                timeRange: [30, 60],
                heading: 'Step 2: Create Amazon RDS PostgreSQL Database',
                description: 'Provision a managed db.t4g.small PostgreSQL 16 database instance. Open security group port 5432 for the application subnet.',
                uiHighlight: 'Amazon RDS: PostgreSQL 16 Instance',
                screenContent: `
                    <div class="w-full max-w-lg bg-slate-900 border border-slate-700 rounded-xl p-4 text-left shadow-2xl space-y-3">
                        <div class="text-xs font-semibold text-cyan-400 border-b border-slate-800 pb-2">
                            <i class="fa-solid fa-database mr-1"></i> Amazon RDS Instance Provisioned
                        </div>
                        <div class="bg-black/90 p-2.5 rounded border border-slate-700 font-mono text-[11px] text-slate-300 space-y-1">
                            <div class="text-slate-400">aws rds create-db-instance --db-instance-identifier scheduler-rds --db-instance-class db.t4g.small --engine postgres --allocated-storage 20</div>
                            <div class="text-emerald-400">✓ RDS Endpoint: scheduler-rds.c123456789.us-east-1.rds.amazonaws.com:5432</div>
                            <div class="text-slate-400">Database Name: scheduler_db | Engine: PostgreSQL 16.1</div>
                        </div>
                    </div>
                `
            },
            {
                step: 3,
                timeRange: [60, 90],
                heading: 'Step 3: Build & Push Container Image to AWS ECR',
                description: 'Authenticate Docker with AWS ECR, build the multi-language scheduler container image, and push it to your private registry.',
                uiHighlight: 'Docker & ECR: Image Push',
                screenContent: `
                    <div class="w-full max-w-lg bg-slate-900 border border-indigo-500 rounded-xl p-4 text-left shadow-2xl space-y-3">
                        <div class="text-xs font-semibold text-indigo-400 border-b border-slate-800 pb-2">
                            <i class="fa-solid fa-cloud-arrow-up mr-1"></i> Docker Build &amp; ECR Upload
                        </div>
                        <div class="bg-black/90 p-2.5 rounded border border-slate-700 font-mono text-[11px] text-slate-300 space-y-1">
                            <div class="text-slate-400">aws ecr get-login-password | docker login --username AWS --password-stdin &lt;ECR_URI&gt;</div>
                            <div class="text-amber-300">docker build -t jobscheduler:latest -f gcp/Dockerfile .</div>
                            <div class="text-amber-300">docker tag jobscheduler:latest &lt;ECR_URI&gt;:latest</div>
                            <div class="text-emerald-400">docker push &lt;ECR_URI&gt;:latest [Pushed: 180MB]</div>
                        </div>
                    </div>
                `
            },
            {
                step: 4,
                timeRange: [90, 120],
                heading: 'Step 4: Launch Fargate Service on ECS Cluster',
                description: 'Register the ECS task definition with the RDS DATABASE_URL and launch a Fargate service with desired-count 1.',
                uiHighlight: 'AWS ECS Fargate: Service Running',
                screenContent: `
                    <div class="w-full max-w-lg bg-black/90 border border-emerald-500 rounded-xl p-3 text-left font-mono text-[11px] shadow-2xl space-y-2">
                        <div class="flex items-center justify-between text-emerald-400 border-b border-slate-800 pb-1">
                            <span>✓ AWS ECS Fargate Service Running</span>
                            <span class="text-slate-400">LaunchType: FARGATE</span>
                        </div>
                        <div class="text-slate-300">Task ARN: <span class="text-slate-400">arn:aws:ecs:us-east-1:123456789012:task/...</span></div>
                        <div class="text-slate-400">RDS Database: <span class="text-emerald-400">Connected &amp; Verified</span></div>
                        <div class="text-emerald-300">Scheduler worker loops active. Ready for production workloads!</div>
                    </div>
                `
            }
        ]
    }
};

function loadVideoTutorial(id) {
    if (!videoTutorials[id]) return;
    currentVideoTutorial = videoTutorials[id];
    videoCurrentTime = 0;
    isVideoPlaying = false;
    lastAnnouncedStep = null;
    if ('speechSynthesis' in window) window.speechSynthesis.cancel();

    // Update active button styling
    ['ps1_quickstart', 'interval_scheduling', 'file_triggers', 'log_diagnostics', 'gcp_deploy', 'aws_deploy'].forEach(vidId => {
        const btn = document.getElementById(`vid-btn-${vidId}`);
        if (!btn) return;
        if (vidId === id) {
            btn.className = 'p-3 rounded-xl border border-indigo-500 bg-indigo-950/40 text-left transition space-y-1';
        } else {
            btn.className = 'p-3 rounded-xl border border-slate-700 bg-slate-900/40 text-left hover:border-slate-600 transition space-y-1';
        }
    });

    document.getElementById('video-header-title').textContent = currentVideoTutorial.title;
    updateVideoPlayButton();
    renderVideoFrame();
}

function toggleVideoPlay() {
    if (!currentVideoTutorial) loadVideoTutorial('ps1_quickstart');
    isVideoPlaying = !isVideoPlaying;
    updateVideoPlayButton();

    if (isVideoPlaying) {
        // Trigger voice narration for the current step immediately when user starts playing
        const activeStep = currentVideoTutorial.steps.find(
            s => videoCurrentTime >= s.timeRange[0] && videoCurrentTime <= s.timeRange[1]
        ) || currentVideoTutorial.steps[0];
        lastAnnouncedStep = activeStep.step;
        playStepTransitionSound();
        speakNarration(`${activeStep.heading}. ${activeStep.description}`);

        if (videoTimerInterval) clearInterval(videoTimerInterval);
        videoTimerInterval = setInterval(() => {
            if (!isVideoPlaying || !currentVideoTutorial) return;
            videoCurrentTime += 1 * videoPlaybackSpeed;
            if (videoCurrentTime >= currentVideoTutorial.duration) {
                videoCurrentTime = currentVideoTutorial.duration;
                isVideoPlaying = false;
                updateVideoPlayButton();
                clearInterval(videoTimerInterval);
                if ('speechSynthesis' in window) window.speechSynthesis.cancel();
            }
            renderVideoFrame();
        }, 1000);
    } else {
        if (videoTimerInterval) clearInterval(videoTimerInterval);
        if ('speechSynthesis' in window) window.speechSynthesis.cancel();
    }
}

function restartVideo() {
    videoCurrentTime = 0;
    lastAnnouncedStep = null;
    if ('speechSynthesis' in window) window.speechSynthesis.cancel();
    renderVideoFrame();
    if (!isVideoPlaying) toggleVideoPlay();
    else {
        const activeStep = currentVideoTutorial.steps[0];
        lastAnnouncedStep = activeStep.step;
        playStepTransitionSound();
        speakNarration(`${activeStep.heading}. ${activeStep.description}`);
    }
}

function updateVideoPlayButton() {
    const btn = document.getElementById('vid-play-btn');
    if (!btn) return;
    btn.innerHTML = isVideoPlaying ? '<i class="fa-solid fa-pause"></i>' : '<i class="fa-solid fa-play"></i>';
}

function setVideoSpeed(spd) {
    videoPlaybackSpeed = spd;
    ['1x', '15x', '2x'].forEach(s => {
        const b = document.getElementById(`spd-${s}`);
        if (!b) return;
        b.className = 'px-2 py-0.5 rounded bg-slate-700 text-slate-300 hover:bg-slate-600';
    });
    const activeBtn = document.getElementById(`spd-${spd === 1 ? '1x' : spd === 1.5 ? '15x' : '2x'}`);
    if (activeBtn) activeBtn.className = 'px-2 py-0.5 rounded bg-indigo-600 text-white font-semibold';
}

function seekVideo(event) {
    if (!currentVideoTutorial) return;
    const bar = event.currentTarget;
    const rect = bar.getBoundingClientRect();
    const clickX = event.clientX - rect.left;
    const pct = Math.max(0, Math.min(1, clickX / rect.width));
    videoCurrentTime = pct * currentVideoTutorial.duration;
    lastAnnouncedStep = null;
    if ('speechSynthesis' in window) window.speechSynthesis.cancel();
    renderVideoFrame();
    if (isVideoPlaying) {
        const activeStep = currentVideoTutorial.steps.find(
            s => videoCurrentTime >= s.timeRange[0] && videoCurrentTime <= s.timeRange[1]
        ) || currentVideoTutorial.steps[0];
        lastAnnouncedStep = activeStep.step;
        playStepTransitionSound();
        speakNarration(`${activeStep.heading}. ${activeStep.description}`);
    }
}

function jumpToStep(stepNum) {
    if (!currentVideoTutorial) return;
    const targetStep = currentVideoTutorial.steps.find(s => s.step === stepNum);
    if (targetStep) {
        videoCurrentTime = targetStep.timeRange[0];
        lastAnnouncedStep = null;
        if ('speechSynthesis' in window) window.speechSynthesis.cancel();
        renderVideoFrame();
        if (isVideoPlaying) {
            lastAnnouncedStep = targetStep.step;
            playStepTransitionSound();
            speakNarration(`${targetStep.heading}. ${targetStep.description}`);
        }
    }
}

function renderVideoFrame() {
    if (!currentVideoTutorial) return;

    const totalDur = currentVideoTutorial.duration;
    const pct = Math.min(100, (videoCurrentTime / totalDur) * 100);
    const fill = document.getElementById('video-progress-fill');
    if (fill) fill.style.width = `${pct}%`;

    const formatTime = t => {
        const m = Math.floor(t / 60);
        const s = Math.floor(t % 60);
        return `${m}:${s < 10 ? '0' : ''}${s}`;
    };
    const timeDisp = document.getElementById('video-time-display');
    if (timeDisp) timeDisp.textContent = `${formatTime(videoCurrentTime)} / ${formatTime(totalDur)}`;

    // Determine active step
    const activeStep = currentVideoTutorial.steps.find(
        s => videoCurrentTime >= s.timeRange[0] && videoCurrentTime <= s.timeRange[1]
    ) || currentVideoTutorial.steps[currentVideoTutorial.steps.length - 1];

    // Trigger voiceover & sound transition when step advances
    if (isVideoPlaying && activeStep && activeStep.step !== lastAnnouncedStep) {
        lastAnnouncedStep = activeStep.step;
        playStepTransitionSound();
        speakNarration(`${activeStep.heading}. ${activeStep.description}`);
    }

    const badge = document.getElementById('video-step-badge');
    if (badge) {
        badge.textContent = `STEP ${activeStep.step} OF ${currentVideoTutorial.steps.length}`;
        badge.className = `px-2 py-0.5 rounded text-[10px] font-semibold ${currentVideoTutorial.badgeColor}`;
    }

    const stage = document.getElementById('video-stage');
    if (stage) {
        stage.innerHTML = `
            <div class="space-y-1 max-w-xl">
                <div class="text-xs uppercase font-bold tracking-wider text-indigo-400">${activeStep.heading}</div>
                <p class="text-xs text-slate-300 leading-relaxed">${activeStep.description}</p>
            </div>
            ${activeStep.screenContent}
        `;
    }
}

// Check on page load for #help or ?tab=help
document.addEventListener('DOMContentLoaded', () => {
    const urlParams = new URLSearchParams(window.location.search);
    if (urlParams.get('tab') === 'help' || window.location.pathname.includes('/help')) {
        switchTab('help');
    }
});
