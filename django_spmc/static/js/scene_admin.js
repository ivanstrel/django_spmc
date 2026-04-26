/**
 * Dynamic Algorithm Selection for Scene Admin
 * Uses Fetch API (Vanilla JS) and Django Template CSRF Token
 */

document.addEventListener('DOMContentLoaded', function () {
    const projectField = document.getElementById('id_project');
    const algorithmField = document.getElementById('id_algorithm');

    // 1. Get CSRF Token from the Django Form
    // Django Admin forms always include {% csrf_token %} which renders:
    // <input type="hidden" name="csrfmiddlewaretoken" value="...">
    const csrfInput = document.querySelector('[name=csrfmiddlewaretoken]');
    const csrfToken = csrfInput ? csrfInput.value : null;

    if (!projectField || !algorithmField) return;

    // Helper to update the dropdown
    async function updateAlgorithms(projectId) {
        if (!projectId) {
            algorithmField.disabled = true;
            algorithmField.innerHTML = '<option value="">---------</option>';
            return;
        }

        // Show loading state
        algorithmField.disabled = true;
        algorithmField.innerHTML = '<option value="">Loading...</option>';

        try {
            const response = await fetch(`/api/projects/${projectId}/algorithms/`, {
                method: 'GET',
                headers: {
                    'X-CSRFToken': csrfToken, // Use token from DOM
                    'Content-Type': 'application/json',
                    'X-Requested-With': 'XMLHttpRequest' // Good practice for Django
                }
            });

            if (!response.ok) {
                throw new Error(`HTTP error! status: ${response.status}`);
            }

            const data = await response.json();

            if (data.length > 0) {
                let options = '<option value="">---------</option>';
                data.forEach(algo => {
                    options += `<option value="${algo.id}">${algo.name}</option>`;
                });
                algorithmField.innerHTML = options;
                algorithmField.disabled = false;
            } else {
                algorithmField.innerHTML = '<option value="">No algorithms available</option>';
                algorithmField.disabled = true;
            }
        } catch (error) {
            console.error('Error fetching algorithms:', error);
            algorithmField.innerHTML = '<option value="">Error loading algorithms</option>';
            algorithmField.disabled = true;
        }
    }

    // 2. Initial Load
    // If we are editing an existing object, the project field already has a value
    const initialProject = projectField.value;
    if (initialProject) {
        updateAlgorithms(initialProject);
    } else {
        // If creating new, disable algorithm until project is picked
        algorithmField.disabled = true;
    }

    // 3. Listen for Changes
    projectField.addEventListener('change', function () {
        updateAlgorithms(this.value);
    });
});