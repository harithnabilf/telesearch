// app/static/js/script.js
document.addEventListener('DOMContentLoaded', function() {
    const searchForm = document.getElementById('searchForm');
    const locationQueryInput = document.getElementById('locationQuery');
    const loader = document.getElementById('loader');
    const mainContextMenu = document.getElementById('rowContextMenu');
    const tooltipElement = document.getElementById('tooltip');
    const availableTableContainer = document.getElementById('availableResultsTable-container');
    const unavailableTableContainer = document.getElementById('unavailableResultsTable-container');
    const statsContainer = document.querySelector('.stats-container');
    const noResultsMessageElement = document.getElementById('noResultsMessage');


    // --- Initial Display Logic ---
    // If stats are not present (which means it's not a search result page from POST)
    // and the table containers exist, hide them.
    if (!statsContainer && availableTableContainer && unavailableTableContainer) {
        // This check is now mostly handled by the 'hidden-on-load' class in HTML,
        // but we can be explicit here too.
        if (availableTableContainer.querySelector('tbody tr.data-row') === null) {
             // availableTableContainer.style.display = 'none'; // Already handled by hidden-on-load
        }
        if (unavailableTableContainer.querySelector('tbody tr.data-row') === null) {
            // unavailableTableContainer.style.display = 'none'; // Already handled by hidden-on-load
        }
    }
    if (noResultsMessageElement && noResultsMessageElement.textContent.trim() === "") {
        noResultsMessageElement.classList.add('hidden-on-load');
    }


    // --- New Search Behavior ---
    if (searchForm) {
        searchForm.addEventListener('submit', function(event) {
            // Hide table containers
            if(availableTableContainer) availableTableContainer.style.display = 'none';
            if(unavailableTableContainer) unavailableTableContainer.style.display = 'none';
            
            // Clear table bodies (still good practice if they were somehow visible)
            document.querySelectorAll('.sortable-table tbody').forEach(tbody => tbody.innerHTML = '');
            
            if (statsContainer) statsContainer.style.display = 'none';
            if (noResultsMessageElement) noResultsMessageElement.style.display = 'none';
            
            if (loader) loader.style.display = 'block';
        });
    }
    
    if (locationQueryInput) {
        locationQueryInput.addEventListener('keypress', function(event) {
            if (event.key === 'Enter') {
                event.preventDefault();
                if (searchForm && locationQueryInput.value.trim() !== '') {
                    searchForm.requestSubmit();
                }
            }
        });
    }

    function handleTableRowClick(event) {
        let target = event.target;
        if (target.tagName === 'A' || target.classList.contains('palette-swatch-item')) {
            return;
        }
        while (target && target.tagName !== 'TR') {
            target = target.parentElement;
        }

        if (target && target.tagName === 'TR' && target.classList.contains('data-row')) {
            const nextRow = target.nextElementSibling;
            if (nextRow && nextRow.classList.contains('details-row')) {
                if (currentlyOpenDetailsRow && currentlyOpenDetailsRow !== nextRow) {
                    currentlyOpenDetailsRow.style.display = 'none';
                }
                if (nextRow.style.display === 'none' || nextRow.style.display === '') {
                    nextRow.style.display = 'table-row';
                    currentlyOpenDetailsRow = nextRow;
                } else {
                    nextRow.style.display = 'none';
                    currentlyOpenDetailsRow = null;
                }
            }
        }
    }

    function handleTableContextMenu(event) {
        event.preventDefault();
        hideTooltip();
        
        let target = event.target;
        while (target && target.tagName !== 'TR') {
            target = target.parentElement;
        }
        if (target && target.tagName === 'TR' && target.classList.contains('data-row')) {
            currentContextRow = target;
            
            const moveToOption = mainContextMenu.querySelector('li[data-action="move-row"]');
            const currentTableId = currentContextRow.closest('table').id;
            if (currentTableId === 'availableResultsTable') {
                moveToOption.textContent = 'Move to Unavailable';
            } else {
                moveToOption.textContent = 'Move to Available';
            }

            mainContextMenu.style.top = `${event.pageY}px`;
            mainContextMenu.style.left = `${event.pageX}px`;
            mainContextMenu.style.display = 'block';
        }
    }
    
    document.addEventListener('click', function(event) {
        if (!mainContextMenu.contains(event.target) && 
            (!currentContextRow || !currentContextRow.contains(event.target) || !event.target.classList.contains('palette-swatch-item'))) {
            mainContextMenu.style.display = 'none';
        }
    });

    mainContextMenu.addEventListener('click', function(event) {
        const targetLi = event.target.closest('li');
        const targetSwatch = event.target.closest('.palette-swatch-item');

        if (currentContextRow) {
            if (targetSwatch) { 
                currentContextRow.classList.remove('row-soft-red', 'row-soft-yellow', 'row-soft-green');
                const colorClass = targetSwatch.dataset.colorClass;
                if (colorClass !== 'row-remove-color') {
                    currentContextRow.classList.add(colorClass);
                }
                mainContextMenu.style.display = 'none';
            } else if (targetLi && targetLi.dataset.action === 'move-row') { 
                moveTableRow(currentContextRow);
                mainContextMenu.style.display = 'none';
            }
        }
    });

    function updateTableCounts() {
        document.querySelectorAll('h2[data-table-id]').forEach(header => {
            const tableId = header.dataset.tableId;
            const table = document.getElementById(tableId);
            if (table) {
                const count = table.querySelectorAll('tbody tr.data-row').length;
                header.querySelector('.listing-count').textContent = count;
            }
        });
    }

    function moveTableRow(rowToMove) {
        const detailsRowToMove = rowToMove.nextElementSibling;
        const sourceTable = rowToMove.closest('table');
        const sourceTableId = sourceTable.id;
        let targetTableId, targetTable;

        if (sourceTableId === 'availableResultsTable') {
            targetTableId = 'unavailableResultsTable';
        } else {
            targetTableId = 'availableResultsTable';
        }
        targetTable = document.getElementById(targetTableId);

        if (targetTable) {
            const targetTbody = targetTable.querySelector('tbody');
            targetTbody.appendChild(rowToMove);
            if (detailsRowToMove && detailsRowToMove.classList.contains('details-row')) {
                targetTbody.appendChild(detailsRowToMove);
            }
            updateTableCounts();
        }
    }

    function showTooltip(event) {
        const cell = event.target.closest('.truncate-column');
        if (cell && (cell.scrollWidth > cell.clientWidth || (cell.querySelector('a') && cell.querySelector('a').scrollWidth > cell.clientWidth) )) {
            tooltipElement.innerHTML = cell.getAttribute('title') || cell.textContent;
            tooltipElement.style.display = 'block';
            tooltipElement.style.left = `${event.pageX + 10}px`;
            tooltipElement.style.top = `${event.pageY + 10}px`;
        }
    }
    function hideTooltip() {
        tooltipElement.style.display = 'none';
    }
    function updateTooltipPosition(event) {
        if (tooltipElement.style.display === 'block') {
            tooltipElement.style.left = `${event.pageX + 10}px`;
            tooltipElement.style.top = `${event.pageY + 10}px`;
        }
    }

    function sortTable(table, columnIndex, sortType, direction) {
        const tbody = table.querySelector('tbody');
        const rows = Array.from(tbody.querySelectorAll('tr.data-row')); 
        const rowMap = new Map();
        rows.forEach(row => {
            const details = row.nextElementSibling;
            if (details && details.classList.contains('details-row')) {
                rowMap.set(row, details);
            }
        });

        rows.sort((rowA, rowB) => {
            let valA, valB;
            if (sortType === 'date') {
                valA = new Date(rowA.cells[columnIndex].dataset.dateValue);
                valB = new Date(rowB.cells[columnIndex].dataset.dateValue);
            } else if (sortType === 'number') {
                valA = parseFloat(rowA.cells[columnIndex].dataset.priceValue);
                valB = parseFloat(rowB.cells[columnIndex].dataset.priceValue);
                if (valA === -1) valA = direction === 'asc' ? Infinity : -Infinity;
                if (valB === -1) valB = direction === 'asc' ? Infinity : -Infinity;
            } else { 
                valA = rowA.cells[columnIndex].textContent.trim().toLowerCase();
                valB = rowB.cells[columnIndex].textContent.trim().toLowerCase();
            }
            if (valA < valB) return direction === 'asc' ? -1 : 1;
            if (valA > valB) return direction === 'asc' ? 1 : -1;
            return 0;
        });
        tbody.innerHTML = '';
        rows.forEach(row => {
            tbody.appendChild(row);
            if (rowMap.has(row)) {
                tbody.appendChild(rowMap.get(row));
            }
        });
    }

    function initializeTableInteractions(tableElement) {
        if (!tableElement) return;
        const tableContainer = document.getElementById(tableElement.id + '-container');

        // Show container only if table has rows
        if (tableElement.querySelector('tbody tr.data-row')) {
            if(tableContainer) tableContainer.style.display = 'block';
        } else {
            if(tableContainer) tableContainer.style.display = 'none';
        }


        tableElement.addEventListener('click', handleTableRowClick);
        tableElement.addEventListener('contextmenu', handleTableContextMenu);
        tableElement.querySelectorAll('.truncate-column').forEach(cell => {
            cell.addEventListener('mouseenter', showTooltip);
            cell.addEventListener('mouseleave', hideTooltip);
            cell.addEventListener('mousemove', updateTooltipPosition);
        });
        tableElement.querySelectorAll('th[data-sortable="true"]').forEach((headerCell) => {
            headerCell.addEventListener('click', () => {
                const sortType = headerCell.dataset.sortType;
                let currentDirection = headerCell.dataset.sortDirection;
                tableElement.querySelectorAll('th[data-sortable="true"]').forEach(th => {
                    if (th !== headerCell) th.dataset.sortDirection = 'none';
                });
                currentDirection = (currentDirection === 'none' || currentDirection === 'desc') ? 'asc' : 'desc';
                headerCell.dataset.sortDirection = currentDirection;
                let columnIndex = Array.from(headerCell.parentNode.children).indexOf(headerCell);
                sortTable(tableElement, columnIndex, sortType, currentDirection);
            });
        });
        const defaultSortColName = tableElement.dataset.defaultSortCol;
        const defaultSortDir = tableElement.dataset.defaultSortDir;
        let defaultSortColIndex = -1;
        let sortTypeForDefault = '';
        tableElement.querySelectorAll('thead th').forEach((th, index) => {
            if (defaultSortColName === 'date' && th.dataset.sortType === 'date') {
                defaultSortColIndex = index;
                sortTypeForDefault = 'date';
                th.dataset.sortDirection = defaultSortDir;
            } else if (defaultSortColName === 'price' && th.dataset.sortType === 'number') {
                defaultSortColIndex = index;
                sortTypeForDefault = 'number';
                th.dataset.sortDirection = defaultSortDir;
            }
        });
        if (defaultSortColIndex !== -1) {
            sortTable(tableElement, defaultSortColIndex, sortTypeForDefault, defaultSortDir);
        }
    }
    
    initializeTableInteractions(document.getElementById('availableResultsTable'));
    initializeTableInteractions(document.getElementById('unavailableResultsTable'));

    // Ensure "No results" message is correctly shown or hidden after initial load
    if (noResultsMessageElement) {
        const availableRows = document.querySelectorAll('#availableResultsTable tbody tr.data-row').length;
        const unavailableRows = document.querySelectorAll('#unavailableResultsTable tbody tr.data-row').length;
        if (locationQueryInput.value.trim() !== "" && availableRows === 0 && unavailableRows === 0 && !statsContainer) {
            // This case is tricky: if query has value but no results and no stats (e.g. error page)
            // The Jinja handles this. This JS part is more for initial load.
        } else if (locationQueryInput.value.trim() === "" && availableRows === 0 && unavailableRows === 0) {
            noResultsMessageElement.style.display = 'none';
        }
    }

});